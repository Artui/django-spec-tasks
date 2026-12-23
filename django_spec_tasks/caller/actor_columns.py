from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django_service_specs import ActingFor, Impersonating

from django_spec_tasks.models.utils import actor_key


def actor_columns(actor: Any) -> dict[str, Any]:
    """What a row records of ``actor``, refusing with ``TypeError`` whom no worker could load."""
    if isinstance(actor, Impersonating):
        first, subject = _pair(actor.actor), _pair(actor.subject)
        return {"actor_pk": first[1], "people": {"actor": first, "subject": subject}}
    if isinstance(actor, ActingFor):
        pairs = [_pair(link) for link in actor.chain]
        return {"actor_pk": pairs[0][1], "people": {"acting_for": pairs}}
    if actor is None:
        return {"actor_pk": None, "people": None}
    key = actor_key(actor)
    if key is None:
        raise TypeError(
            f"actor {actor!r} has no primary key, so the worker could not load it. Pass "
            "actor=None for a system run; an unauthenticated call is not one."
        )
    return {"actor_pk": str(key), "people": None}


def _pair(person: Any) -> list[str]:
    """``person`` as the kernel's ``(kind, id)``; the tests' ``another-model`` and ``unsaved``."""
    key = actor_key(person)
    if not isinstance(person, get_user_model()) or key is None:
        raise TypeError(
            f"actor names a {person.__class__.__name__} that is no saved row of AUTH_USER_MODEL, "
            "so the worker could not load it. Everyone in an Impersonating or an ActingFor is one."
        )
    return ["user", str(key)]
