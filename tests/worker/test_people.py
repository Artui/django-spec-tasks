from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.db.models import JSONField, Value
from django_service_specs import (
    ActingFor,
    Impersonating,
    PermissionCheck,
    PrincipalUnavailable,
    ServiceSpec,
    SpecRegistry,
    Unrestricted,
    resolve_principal,
)

from django_spec_tasks.binding.task_binding import TaskBinding
from django_spec_tasks.caller.enqueue import enqueue
from django_spec_tasks.models.spec_run import SpecRun
from django_spec_tasks.types.run_state import RunState
from django_spec_tasks.worker.run_spec import run_spec
from tests.impersonation_policy import POLICY
from tests.worker.conftest import SPEC_NAME

pytestmark = pytest.mark.django_db

User = get_user_model()

COMPOSITES = [Impersonating, lambda *people: ActingFor(people)]

# What the service was handed, in order: empty is a run that never reached it.
_seen: list[tuple[Any, Any]] = []


def _service(user: Any, impersonator: Any) -> None:
    _seen.append((user, impersonator))


class _IsStaff(PermissionCheck):
    def has_permission(self, principal: Any, spec: Any) -> bool:
        return principal.is_staff


class _IsMember(PermissionCheck):
    def has_permission(self, principal: Any, spec: Any) -> bool:
        return principal.first_name == "member"


OPEN = ServiceSpec(service=_service, permissions=[Unrestricted()])
GATED = ServiceSpec(service=_service, permissions=[_IsStaff()])


@pytest.fixture(autouse=True)
def policy(settings: Any) -> None:
    settings.SERVICE_SPECS_IMPERSONATION_POLICY = POLICY
    _seen.clear()


@pytest.fixture
def staff() -> Any:
    return User.objects.create(username="grace", is_staff=True)


@pytest.fixture
def customer() -> Any:
    return User.objects.create(username="ada")


class _SilentQueue:
    def enqueue(self, run_id: str) -> None: ...


@pytest.fixture
def enqueued() -> Callable[..., SpecRun]:
    """A row ``enqueue`` itself wrote, so what the worker reads is what the caller records."""

    def build(actor: Any, spec: ServiceSpec = OPEN, **binding_fields: Any) -> SpecRun:
        registry = SpecRegistry()
        registry.register(SPEC_NAME, spec)
        binding = TaskBinding(
            name="people", registry=registry, backend=_SilentQueue(), **binding_fields
        )
        return SpecRun.objects.get(pk=enqueue(binding, SPEC_NAME, {}, actor=actor))

    return build


def _ran(run: SpecRun) -> SpecRun:
    run_spec(str(run.pk))
    run.refresh_from_db()
    return run


def test_a_run_enqueued_while_impersonating_runs_as_the_subject_with_the_actor_readable(
    enqueued: Callable[..., SpecRun], staff: Any, customer: Any
) -> None:
    run = _ran(enqueued(Impersonating(actor=staff, subject=customer)))

    assert run.state == RunState.SUCCEEDED
    assert _seen == [(customer, staff)]


def test_a_permission_the_subject_lost_refuses_the_impersonated_run(
    enqueued: Callable[..., SpecRun], staff: Any
) -> None:
    member = User.objects.create(username="ada", first_name="member")
    spec = ServiceSpec(service=_service, permissions=[_IsMember()])
    run = enqueued(Impersonating(actor=staff, subject=member), spec)
    User.objects.filter(pk=member.pk).update(first_name="")

    _ran(run)

    assert run.state == RunState.AUTHORIZATION_LAPSED
    assert run.refusal_class == "PermissionCheckDenied"
    assert _seen == []


def test_a_right_withdrawn_after_enqueue_refuses_the_impersonated_run(
    enqueued: Callable[..., SpecRun], staff: Any, customer: Any
) -> None:
    run = enqueued(Impersonating(actor=staff, subject=customer))
    User.objects.filter(pk=staff.pk).update(is_staff=False)

    _ran(run)

    assert run.state == RunState.AUTHORIZATION_LAPSED
    assert run.refusal_class == "NotPermitted"
    assert _seen == []


def test_a_chain_runs_as_the_same_chain(
    enqueued: Callable[..., SpecRun], staff: Any, customer: Any
) -> None:
    agent = User.objects.create(username="agent")

    run = _ran(enqueued(ActingFor((staff, agent, customer))))

    assert run.state == RunState.SUCCEEDED
    assert _seen == [(ActingFor((staff, agent, customer)), None)]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_a_chain_is_refused_when_one_link_no_longer_may(
    enqueued: Callable[..., SpecRun], index: int
) -> None:
    links = [User.objects.create(username=f"link-{n}", is_staff=True) for n in range(3)]
    run = enqueued(ActingFor(tuple(links)), GATED)
    User.objects.filter(pk=links[index].pk).update(is_staff=False)

    _ran(run)

    assert run.state == RunState.AUTHORIZATION_LAPSED
    assert run.refusal_class == "PermissionCheckDenied"
    assert _seen == []


@pytest.mark.parametrize("composite", COMPOSITES, ids=["impersonating", "chain"])
@pytest.mark.parametrize("who", ["staff", "customer"])
@pytest.mark.parametrize("deleted", [True, False], ids=["deleted", "deactivated"])
def test_one_person_gone_ends_the_run_and_nobody_s_key_is_shown(
    enqueued: Callable[..., SpecRun],
    staff: Any,
    customer: Any,
    composite: Any,
    who: str,
    deleted: bool,
) -> None:
    run = enqueued(composite(staff, customer))
    gone = User.objects.filter(pk={"staff": staff, "customer": customer}[who].pk)
    if deleted:
        gone.delete()
    else:
        gone.update(is_active=False)

    _ran(run)

    assert run.state == RunState.AUTHORIZATION_LAPSED
    assert run.refusal_class == "PrincipalUnavailable"
    assert run.refusal_detail["message"] == PrincipalUnavailable.default_message
    assert _seen == []


@pytest.mark.parametrize("composite", COMPOSITES, ids=["impersonating", "chain"])
@pytest.mark.parametrize("answer", [None, AnonymousUser()], ids=["none", "anonymous"])
@pytest.mark.parametrize("who", [0, 1])
def test_a_resolver_naming_nobody_for_one_person_never_runs_as_anyone_else(
    enqueued: Callable[..., SpecRun],
    staff: Any,
    customer: Any,
    composite: Any,
    answer: Any,
    who: int,
) -> None:
    nobody = str((staff, customer)[who].pk)
    run = enqueued(
        composite(staff, customer),
        resolve_actor=lambda pk: answer if pk == nobody else resolve_principal(pk),
    )

    _ran(run)

    assert run.state == RunState.AUTHORIZATION_LAPSED
    assert run.refusal_class == "PrincipalUnavailable"
    assert _seen == []


@pytest.mark.parametrize(
    "resolve_actor",
    [lambda pk: User.objects.filter(pk=pk).first(), lambda pk: AnonymousUser()],
    ids=["deleted", "anonymous"],
)
def test_a_resolver_naming_nobody_for_a_plain_user_never_runs_it_as_the_system(
    enqueued: Callable[..., SpecRun], staff: Any, resolve_actor: Callable[[str], Any]
) -> None:
    run = enqueued(staff, resolve_actor=resolve_actor)
    User.objects.filter(pk=staff.pk).delete()

    _ran(run)

    assert run.state == RunState.AUTHORIZATION_LAPSED
    assert run.refusal_class == "PrincipalUnavailable"
    assert _seen == []


def test_a_system_run_asks_no_resolver_and_runs_as_nobody(
    enqueued: Callable[..., SpecRun],
) -> None:
    run = _ran(enqueued(None, resolve_actor=lambda pk: AnonymousUser()))

    assert run.state == RunState.SUCCEEDED
    assert _seen == [(None, None)]


@pytest.mark.parametrize("composite", COMPOSITES, ids=["impersonating", "chain"])
def test_each_person_goes_through_the_binding_s_resolver_by_the_key_as_a_string(
    enqueued: Callable[..., SpecRun], staff: Any, customer: Any, composite: Any
) -> None:
    asked: list[Any] = []

    def resolve_actor(pk: str) -> Any:
        asked.append(pk)
        return resolve_principal(pk)

    run = _ran(enqueued(composite(staff, customer), resolve_actor=resolve_actor))

    assert run.state == RunState.SUCCEEDED
    assert asked == [str(staff.pk), str(customer.pk)]


_PAIR = ["user", "1"]


@pytest.mark.parametrize(
    "people",
    [
        {},
        [],
        0,
        False,
        "",
        [_PAIR, _PAIR],
        {"actor": _PAIR},
        {"subject": _PAIR},
        {"actor": _PAIR, "subject": _PAIR, "acting_for": [_PAIR, _PAIR]},
        {"acting_for": [_PAIR, _PAIR], "reason": "ticket"},
        {"actor": _PAIR, "subject": None},
        {"actor": _PAIR, "subject": ["client", "1"]},
        {"actor": _PAIR, "subject": ["user", 1]},
        {"actor": _PAIR, "subject": ["user"]},
        {"actor": _PAIR, "subject": ["user", "1", "x"]},
        {"acting_for": None},
        {"acting_for": {"actor": _PAIR, "subject": _PAIR}},
        {"acting_for": []},
        {"acting_for": [_PAIR]},
        {"acting_for": [_PAIR, ["client", "1"]]},
    ],
    ids=str,
)
def test_a_column_no_enqueue_wrote_ends_the_run_and_never_runs_it_as_its_owner(
    make_run: Callable[..., SpecRun], staff: Any, people: Any
) -> None:
    # Any key resolves, so only the column can refuse; a chain of one is the kernel's to refuse.
    asked: list[str] = []

    def resolve_actor(pk: str) -> Any:
        asked.append(pk)
        return staff

    run = make_run(OPEN, actor_pk=str(staff.pk), resolve_actor=resolve_actor)
    SpecRun.objects.filter(pk=run.pk).update(people=people)

    _ran(run)

    assert run.state == RunState.FAILED
    assert "ValueError" in run.traceback
    assert asked == (["1"] if people == {"acting_for": [_PAIR]} else [])
    assert _seen == []


def test_a_json_null_in_people_runs_the_run_by_its_actor_pk(
    make_run: Callable[..., SpecRun], staff: Any
) -> None:
    run = make_run(OPEN, actor_pk=str(staff.pk))
    SpecRun.objects.filter(pk=run.pk).update(people=Value(None, JSONField()))

    _ran(run)

    assert run.state == RunState.SUCCEEDED
    assert _seen == [(staff, None)]


@pytest.mark.parametrize("composite", COMPOSITES, ids=["impersonating", "chain"])
def test_around_run_is_handed_everyone(
    enqueued: Callable[..., SpecRun], staff: Any, customer: Any, composite: Any
) -> None:
    entered: list[Any] = []

    run = _ran(enqueued(composite(staff, customer), around_run=_entering(entered)))

    assert run.state == RunState.SUCCEEDED
    assert entered == [composite(staff, customer)]


def test_around_run_is_entered_before_the_policy_is_asked_again(
    enqueued: Callable[..., SpecRun], staff: Any, customer: Any
) -> None:
    entered: list[Any] = []
    run = enqueued(Impersonating(staff, customer), around_run=_entering(entered))
    User.objects.filter(pk=staff.pk).update(is_staff=False)

    _ran(run)

    assert run.state == RunState.AUTHORIZATION_LAPSED
    assert entered == [Impersonating(staff, customer)]


def _entering(entered: list[Any]) -> Callable[[Any, Any], Any]:
    def around_run(run: Any, principal: Any) -> Any:
        entered.append(principal)
        return nullcontext()

    return around_run
