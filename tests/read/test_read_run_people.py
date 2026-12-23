from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django_service_specs import ActingFor, Impersonating, NotPermitted

from django_spec_tasks.binding.task_binding import TaskBinding
from django_spec_tasks.caller.enqueue import enqueue
from django_spec_tasks.read.read_run import read_run
from tests.impersonation_policy import POLICY

pytestmark = pytest.mark.django_db

MakeBinding = Callable[..., TaskBinding]


@pytest.fixture(autouse=True)
def policy(settings: Any) -> None:
    settings.SERVICE_SPECS_IMPERSONATION_POLICY = POLICY


@pytest.fixture
def staff() -> User:
    return User.objects.create_user("staff", is_staff=True)


# The rule ``docs/operating.md`` shows.
def subject_reads(principal: Any, run: Any) -> bool:
    key = getattr(principal, get_user_model()._meta.pk.attname, None)
    subject = (run.people or {}).get("subject")
    return subject is not None and subject == ["user", str(key)]


def test_whoever_started_an_impersonated_run_reads_it_and_the_subject_does_not(
    make_binding: MakeBinding, staff: User, owner: User
) -> None:
    binding = make_binding()
    run_id = enqueue(binding, "do_it", {}, actor=Impersonating(actor=staff, subject=owner))

    assert read_run(binding, run_id, staff).id == run_id
    with pytest.raises(NotPermitted):
        read_run(binding, run_id, owner)


def test_only_the_first_link_of_a_chain_reads_its_run(
    make_binding: MakeBinding, staff: User, owner: User, stranger: User
) -> None:
    binding = make_binding()
    run_id = enqueue(binding, "do_it", {}, actor=ActingFor((staff, stranger, owner)))

    assert read_run(binding, run_id, staff).id == run_id
    for later in (stranger, owner):
        with pytest.raises(NotPermitted):
            read_run(binding, run_id, later)


def test_can_read_may_let_the_subject_in_and_nobody_else(
    make_binding: MakeBinding, staff: User, owner: User, stranger: User
) -> None:
    binding = make_binding(can_read=subject_reads)
    run_id = enqueue(binding, "do_it", {}, actor=Impersonating(actor=staff, subject=owner))
    plain_id = enqueue(binding, "do_it", {}, actor=staff)

    assert read_run(binding, run_id, owner).id == run_id
    for refused, principal in ((run_id, stranger), (run_id, None), (plain_id, owner)):
        with pytest.raises(NotPermitted):
            read_run(binding, refused, principal)


@pytest.mark.parametrize("mine", [True, False], ids=["started-by-them", "the-subject-s-own"])
def test_an_impersonating_principal_owns_nothing_and_is_can_read_s_to_judge(
    make_binding: MakeBinding, staff: User, owner: User, mine: bool
) -> None:
    both = Impersonating(actor=staff, subject=owner)
    offered: list[Any] = []
    strict = make_binding()
    asking = make_binding(can_read=lambda principal, run: offered.append(principal) or True)
    actor = both if mine else owner

    with pytest.raises(NotPermitted):
        read_run(strict, enqueue(strict, "do_it", {}, actor=actor), both)
    assert read_run(asking, enqueue(asking, "do_it", {}, actor=actor), both)
    assert offered == [both]


def test_a_user_subclass_with_a_key_of_its_own_reads_the_run_that_user_started(
    make_binding: MakeBinding, owner: User, stranger: User, keyed_child: Callable[..., Any]
) -> None:
    binding = make_binding()
    run_id = enqueue(binding, "do_it", {}, actor=owner)

    assert read_run(binding, run_id, keyed_child(owner, own=stranger.pk)).id == run_id


def test_a_user_subclass_s_own_key_reads_nobody_else_s_run(
    make_binding: MakeBinding, owner: User, stranger: User, keyed_child: Callable[..., Any]
) -> None:
    binding = make_binding()
    run_id = enqueue(binding, "do_it", {}, actor=owner)

    with pytest.raises(NotPermitted):
        read_run(binding, run_id, keyed_child(stranger, own=owner.pk))


def test_the_documented_rule_knows_a_subject_that_is_such_a_subclass(
    make_binding: MakeBinding,
    staff: User,
    owner: User,
    stranger: User,
    keyed_child: Callable[..., Any],
) -> None:
    binding = make_binding(can_read=subject_reads)
    run_id = enqueue(binding, "do_it", {}, actor=Impersonating(actor=staff, subject=owner))

    assert read_run(binding, run_id, keyed_child(owner, own=stranger.pk)).id == run_id
    with pytest.raises(NotPermitted):
        read_run(binding, run_id, keyed_child(stranger, own=owner.pk))
