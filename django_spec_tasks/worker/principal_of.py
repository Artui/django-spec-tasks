from __future__ import annotations

from typing import Any

from django_service_specs import ActingFor, Impersonating, PrincipalUnavailable

from django_spec_tasks.binding.task_binding import TaskBinding
from django_spec_tasks.models.spec_run import SpecRun


def principal_of(run: SpecRun, binding: TaskBinding) -> Any:
    """Whom ``run`` runs as, each looked up again; ``people`` no enqueue wrote is a fault."""
    match run.people:
        case None:
            return None if run.actor_pk is None else binding.resolve_actor(run.actor_pk)
        case {"actor": actor, "subject": subject, **others} if not others:
            return Impersonating(*_resolved([actor, subject], binding))
        case {"acting_for": [*links], **others} if not others:
            return ActingFor(_resolved(links, binding))
    raise ValueError("SpecRun.people is neither an actor and a subject nor a chain.")


def _resolved(pairs: list[Any], binding: TaskBinding) -> tuple[Any, ...]:
    """Every pair is read before anyone is looked up."""
    keys = [_key(pair) for pair in pairs]
    return tuple(_person(key, binding) for key in keys)


def _key(pair: Any) -> str:
    match pair:
        case ["user", str(key)]:
            return key
    raise ValueError("SpecRun.people holds something other than a user's (kind, id) pair.")


def _person(key: str, binding: TaskBinding) -> Any:
    """A resolver's ``None`` or anonymous answer is nobody, never a system run."""
    person = binding.resolve_actor(key)
    if getattr(person, "pk", None) is None:
        raise PrincipalUnavailable(f"The binding resolves nobody from {key!r}.")
    return person
