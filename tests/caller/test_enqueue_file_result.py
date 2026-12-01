from __future__ import annotations

from typing import Any

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django_service_specs import FilePresenter, SelectorKind, SelectorSpec, Unrestricted

from django_spec_tasks.binding.task_binding import TaskBinding
from django_spec_tasks.caller.enqueue import enqueue
from django_spec_tasks.models.spec_run import SpecRun
from tests.caller.conftest import RecordingBackend

pytestmark = pytest.mark.django_db(transaction=True)


def _file_spec(kind: SelectorKind) -> SelectorSpec:
    return SelectorSpec(
        kind=kind,
        selector=lambda: b"%PDF",
        presenter=FilePresenter("application/pdf", filename="report.pdf"),
        permissions=[Unrestricted()],
    )


def test_a_file_spec_registered_after_the_binding_is_enqueued(
    binding: TaskBinding, backend: RecordingBackend, user: Any
) -> None:
    binding.registry.register("report", _file_spec(SelectorKind.RETRIEVE))
    with transaction.atomic():
        run_id = enqueue(binding, "report", {}, actor=user)
    assert backend.sent == [run_id]


def test_a_list_of_files_registered_after_the_binding_is_refused_at_enqueue(
    binding: TaskBinding, backend: RecordingBackend, user: Any
) -> None:
    binding.registry.register("reports", _file_spec(SelectorKind.LIST))
    with transaction.atomic(), pytest.raises(ImproperlyConfigured) as refused:
        enqueue(binding, "reports", {}, actor=user)
    assert "TaskBinding 'enqueue-tests' cannot run spec 'reports'" in str(refused.value)
    assert "presents a list of rows" in str(refused.value)
    assert not SpecRun.objects.exists()
    assert backend.sent == []
