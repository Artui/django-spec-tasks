from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
from django.http import Http404
from django_service_specs import (
    ContextArguments,
    ContextRowNotFound,
    DataclassPresenter,
    NotPermitted,
    Parameter,
    Parameters,
    SelectorKind,
    SelectorSpec,
    ServiceSpec,
    SpecRegistry,
    Unrestricted,
    call_transport,
)

from django_spec_tasks.binding.task_binding import TaskBinding
from django_spec_tasks.caller.enqueue import enqueue
from django_spec_tasks.models.spec_run import SpecRun
from django_spec_tasks.types.run_state import RunState
from django_spec_tasks.worker.run_spec import run_spec
from tests.caller.conftest import RecordingBackend

pytestmark = pytest.mark.django_db


@dataclass
class _Found:
    note_id: int


class _Scope:
    """A spec reading its scope off a view, and the builds that made it."""

    def __init__(self, *, gone: tuple[int, ...] = ()) -> None:
        self.gone = set(gone)
        self.refuse = False
        self.builds: list[Any] = []
        self.spec = ServiceSpec(
            service=self._service,
            kwargs=self._scope,
            permissions=[Unrestricted()],
            context_arguments=ContextArguments(
                parameters=Parameters.of(Parameter("id", "integer", required=True)),
                build=self._build,
            ),
        )

    def _build(self, *, arguments: Any, call_context: Any) -> dict[str, Any]:
        self.builds.append(call_transport(call_context))
        if self.refuse:
            raise NotPermitted
        if arguments["id"] in self.gone:
            raise Http404
        return {"view": SimpleNamespace(kwargs={"id": arguments["id"]})}

    @staticmethod
    def _scope(*, view: Any) -> dict[str, Any]:
        return {"note_id": view.kwargs["id"]}

    @staticmethod
    def _service(*, note_id: int) -> dict[str, Any]:
        return {"note_id": note_id}

    def binding(self, name: str) -> TaskBinding:
        registry = SpecRegistry()
        registry.register("scoped", self.spec)
        return TaskBinding(name=name, registry=registry, backend=RecordingBackend())


def test_the_arguments_are_stored_and_the_worker_builds_its_own_view() -> None:
    scope = _Scope()
    binding = scope.binding("scoped-run")

    run_id = enqueue(binding, "scoped", {"id": 7}, actor=None)
    assert SpecRun.objects.get(pk=run_id).params == {"id": 7}
    assert scope.builds == ["task"]

    run_spec(run_id)

    run = SpecRun.objects.get(pk=run_id)
    assert run.state == RunState.SUCCEEDED
    assert run.output == {"note_id": 7}
    assert scope.builds == ["task", "task"]


def test_a_scope_that_is_gone_at_the_worker_ends_the_run_as_not_found() -> None:
    scope = _Scope()
    run_id = enqueue(scope.binding("scoped-gone"), "scoped", {"id": 7}, actor=None)
    scope.gone.add(7)

    run_spec(run_id)

    run = SpecRun.objects.get(pk=run_id)
    assert (run.state, run.kind, run.refusal_class) == (
        RunState.REFUSED,
        "not_found",
        "ServiceNotFound",
    )


def test_a_refusal_by_build_at_the_worker_is_the_specs_own() -> None:
    scope = _Scope()
    run_id = enqueue(scope.binding("scoped-lapsed"), "scoped", {"id": 7}, actor=None)
    scope.refuse = True

    run_spec(run_id)

    run = SpecRun.objects.get(pk=run_id)
    assert (run.state, run.refusal_class) == (RunState.AUTHORIZATION_LAPSED, "NotPermitted")


def test_a_selector_whose_scope_is_gone_at_the_worker_finds_nothing_and_succeeds() -> None:
    scope = _Scope()
    scope.spec = SelectorSpec(
        kind=SelectorKind.RETRIEVE,
        selector=lambda note_id: _Found(note_id),
        kwargs=scope._scope,
        permissions=[Unrestricted()],
        presenter=DataclassPresenter(_Found),
        context_arguments=scope.spec.context_arguments,
    )
    run_id = enqueue(scope.binding("scoped-selector"), "scoped", {"id": 7}, actor=None)
    scope.gone.add(7)

    run_spec(run_id)

    run = SpecRun.objects.get(pk=run_id)
    assert (run.state, run.kind, run.refusal_class, run.output) == (
        RunState.SUCCEEDED,
        "not_found",
        None,
        None,
    )


def test_a_scope_that_is_gone_at_enqueue_writes_no_row() -> None:
    scope = _Scope(gone=(7,))
    with pytest.raises(ContextRowNotFound):
        enqueue(scope.binding("scoped-missing"), "scoped", {"id": 7}, actor=None)
    assert not SpecRun.objects.exists()
