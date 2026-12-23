from __future__ import annotations

import dataclasses
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.utils.functional import SimpleLazyObject
from django_service_specs import (
    ActingFor,
    Impersonating,
    NotPermitted,
    PrincipalUnavailable,
    ServiceSpec,
    Unrestricted,
)

from django_spec_tasks.binding.task_binding import TaskBinding
from django_spec_tasks.caller.enqueue import enqueue
from django_spec_tasks.models.spec_run import SpecRun
from tests.caller.conftest import RecordingBackend
from tests.impersonation_policy import POLICY

pytestmark = pytest.mark.django_db

OPEN = {"order": "7"}

# How each composite is built around one person under test, beside a sound one.
AROUND: dict[str, Callable[[Any, Any], Any]] = {
    "actor": lambda sound, person: Impersonating(actor=person, subject=sound),
    "subject": lambda sound, person: Impersonating(actor=sound, subject=person),
    "first link": lambda sound, person: ActingFor((person, sound)),
    "last link": lambda sound, person: ActingFor((sound, person)),
}


@pytest.fixture(autouse=True)
def policy(settings: Any) -> None:
    settings.SERVICE_SPECS_IMPERSONATION_POLICY = POLICY


def _refused(
    binding: TaskBinding, backend: RecordingBackend, actor: Any, error: type[Exception]
) -> str:
    with pytest.raises(error) as raised:
        enqueue(binding, "open", OPEN, actor=actor)
    assert SpecRun.objects.count() == 0
    assert backend.sent == []
    return str(raised.value)


def test_an_impersonation_is_recorded_by_side_and_owned_by_the_actor(
    binding: TaskBinding, staff: Any, user: Any
) -> None:
    run_id = enqueue(binding, "open", OPEN, actor=Impersonating(actor=staff, subject=user))

    run = SpecRun.objects.get(pk=run_id)
    assert run.people == {"actor": ["user", str(staff.pk)], "subject": ["user", str(user.pk)]}
    assert run.actor_pk == str(staff.pk)


def test_a_chain_is_recorded_in_order_and_owned_by_its_first_link(
    binding: TaskBinding, staff: Any, user: Any
) -> None:
    run_id = enqueue(binding, "open", OPEN, actor=ActingFor((staff, user)))

    run = SpecRun.objects.get(pk=run_id)
    assert run.people == {"acting_for": [["user", str(staff.pk)], ["user", str(user.pk)]]}
    assert run.actor_pk == str(staff.pk)


def test_a_user_subclass_with_a_key_of_its_own_is_recorded_by_the_user_s_key(
    binding: TaskBinding, staff: Any, user: Any, keyed_child: Callable[..., Any]
) -> None:
    run_id = enqueue(binding, "open", OPEN, actor=keyed_child(user, own=staff.pk))

    run = SpecRun.objects.get(pk=run_id)
    assert (run.actor_pk, run.people) == (str(user.pk), None)


def test_each_person_who_is_such_a_subclass_is_recorded_by_the_user_s_key(
    binding: TaskBinding, staff: Any, user: Any, keyed_child: Callable[..., Any]
) -> None:
    both = Impersonating(
        actor=keyed_child(staff, own=user.pk), subject=keyed_child(user, own=staff.pk)
    )

    run = SpecRun.objects.get(pk=enqueue(binding, "open", OPEN, actor=both))

    assert run.people == {"actor": ["user", str(staff.pk)], "subject": ["user", str(user.pk)]}
    assert run.actor_pk == str(staff.pk)


@pytest.mark.parametrize("system", [True, False], ids=["system", "user"])
def test_one_person_or_none_leaves_the_column_null(
    binding: TaskBinding, user: Any, system: bool
) -> None:
    run_id = enqueue(binding, "open", OPEN, actor=None if system else user)

    assert SpecRun.objects.filter(pk=run_id, people__isnull=True).exists()


def test_a_request_s_lazy_user_is_a_person(binding: TaskBinding, staff: Any, user: Any) -> None:
    lazy = SimpleLazyObject(lambda: staff)

    run_id = enqueue(binding, "open", OPEN, actor=Impersonating(actor=lazy, subject=user))

    assert SpecRun.objects.get(pk=run_id).people["actor"] == ["user", str(staff.pk)]


@pytest.mark.parametrize("around", AROUND.values(), ids=AROUND)
@pytest.mark.parametrize(
    "person",
    [
        SimpleNamespace(pk=1, is_staff=True),
        AnonymousUser(),
        SimpleLazyObject(AnonymousUser),
        get_user_model()(username="unsaved"),
    ],
    ids=["another-model", "anonymous", "a-request-s-anonymous", "unsaved"],
)
def test_a_person_no_worker_could_load_is_refused_before_a_row_exists(
    binding: TaskBinding, backend: RecordingBackend, staff: Any, around: Any, person: Any
) -> None:
    message = _refused(binding, backend, around(staff, person), TypeError)

    assert person.__class__.__name__ in message
    assert "AUTH_USER_MODEL" in message


@pytest.mark.parametrize("around", AROUND.values(), ids=AROUND)
def test_one_deactivated_person_refuses_the_call(
    binding: TaskBinding, backend: RecordingBackend, staff: Any, deactivated: Any, around: Any
) -> None:
    _refused(binding, backend, around(staff, deactivated), PrincipalUnavailable)


def test_the_policy_is_asked_before_a_row_exists(
    binding: TaskBinding, backend: RecordingBackend, staff: Any, user: Any, settings: Any
) -> None:
    _refused(binding, backend, Impersonating(actor=user, subject=staff), NotPermitted)

    settings.SERVICE_SPECS_IMPERSONATION_POLICY = None
    _refused(binding, backend, Impersonating(actor=staff, subject=user), NotPermitted)


def test_a_spec_that_allows_no_impersonation_refuses_one(
    binding: TaskBinding, backend: RecordingBackend, staff: Any, user: Any
) -> None:
    binding.registry.register(
        "personal",
        ServiceSpec(service=lambda: None, permissions=[Unrestricted()], allow_impersonation=False),
    )

    with pytest.raises(NotPermitted):
        enqueue(binding, "personal", {}, actor=Impersonating(actor=staff, subject=user))
    assert SpecRun.objects.count() == 0


@pytest.mark.parametrize("around", AROUND.values(), ids=AROUND)
def test_carry_is_handed_everyone_and_before_anyone_is_judged(
    binding: TaskBinding, staff: Any, deactivated: Any, around: Any
) -> None:
    offered: list[Any] = []
    TaskBinding._registered.pop(binding.name)
    carrying = dataclasses.replace(binding, carry=lambda actor: offered.append(actor) or {})
    actor = around(staff, deactivated)

    with pytest.raises(PrincipalUnavailable):
        enqueue(carrying, "open", OPEN, actor=actor)

    assert offered == [actor]
