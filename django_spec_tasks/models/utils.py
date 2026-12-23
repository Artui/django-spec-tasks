from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model


def actor_key(person: Any) -> Any:
    """What ``actor_pk`` holds of ``person``: a user's own key, since a subclass may add one."""
    user_model = get_user_model()
    if isinstance(person, user_model):
        return getattr(person, user_model._meta.pk.attname)
    return getattr(person, "pk", None)
