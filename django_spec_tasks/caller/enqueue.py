from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from django.core.exceptions import SuspiciousFileOperation
from django.core.files import File
from django.core.files.storage import default_storage
from django.db import router, transaction
from django_service_specs import (
    build_call_context,
    check_call,
    kernel_spec,
)

from django_spec_tasks.binding.task_binding import TaskBinding
from django_spec_tasks.binding.utils import refuse_unrunnable_spec
from django_spec_tasks.caller.actor_columns import actor_columns
from django_spec_tasks.models.spec_run import SpecRun
from django_spec_tasks.models.storable_json import storable_json
from django_spec_tasks.storage.utils import swap_file_keys
from django_spec_tasks.types.run_state import RunState


def enqueue(
    binding: TaskBinding,
    spec_name: str,
    params: Mapping[str, Any],
    *,
    actor: Any,
) -> str:
    """Record a run of ``spec_name`` and ask the binding's backend to execute it on commit.

    Everything that can be refused while the caller is still on the stack is refused here,
    and a refusal writes no row and sends nothing. What is left is decided by the worker,
    which checks again through the kernel's ``dispatch``: a grant cannot cross a process,
    so none is carried.

    ``actor`` is required. ``None`` is the declared system run, which a spec admits or
    refuses by its own permissions; leaving it out is a ``TypeError``, so an unauthenticated
    call cannot become a system run by omission.

    An ``Impersonating`` or an ``ActingFor`` is recorded person by person, in the row's
    ``people``, and the worker looks everyone up again and dispatches the same shape. The
    run belongs to its first person, the one really acting: a subject reads it only through
    the binding's ``can_read``. The project's impersonation policy is asked here and again
    in the worker.

    A ``file`` parameter takes the key of a file ``default_storage`` holds, at any depth,
    and the worker hands the Validator that file opened. The Validator does not run here.
    A stock one queries, needs the row it acts on, and its answer would not hold by the
    time a worker ran.

    Returns:
        The run's id, as a string. A backend that carries a task id is given this one.

    Raises:
        LookupError: The binding's registry holds no spec of that name.
        TypeError: A ``file`` parameter is given something other than a storage key, or
            a key ``default_storage`` does not hold or refuses to look up; ``actor`` is a
            principal with no primary key (an anonymous user), or names someone who is
            no saved row of ``AUTH_USER_MODEL`` in an ``Impersonating`` or an ``ActingFor``;
            or ``params`` or the carried values would change on their way through JSON.
        PrincipalUnavailable: ``actor`` is deactivated, or anyone it names is.
        InvalidArguments: ``params`` do not fit the spec.
        ContextRowNotFound: The spec's context arguments name a scope that does not exist.
        NotPermitted: ``actor`` fails the spec's class-level permissions, or its ``build``
            refuses, or the impersonation policy or the spec's ``allow_impersonation`` does.
        ImproperlyConfigured: A spec registered after the binding was built is one the
            binding would have refused: it presents a list of files, or the kernel's
            ``check_seeds`` refuses it under the binding's pool seeds.
    """
    registered = binding.registry.get(spec_name)
    if registered is None:
        raise LookupError(f"Binding {binding.name!r} has no spec named {spec_name!r}.")
    spec = registered.spec
    refuse_unrunnable_spec(binding.name, spec_name, spec, binding.pool_seeds)

    recorded = actor_columns(actor)
    carried = dict(binding.carry(actor)) if binding.carry is not None else {}
    _require_json_round_trip(carried, "carried value")

    checked = swap_file_keys(kernel_spec(spec).parameters(), params, _stored_key)
    check_call(
        spec,
        principal=actor,
        arguments=checked,
        pool_seeds=binding.pool_seeds,
        call_context=build_call_context("task", base={"carried": carried}),
    )

    _require_json_round_trip(params, "parameter")

    alias = router.db_for_write(SpecRun)
    run = SpecRun.objects.using(alias).create(
        binding=binding.name,
        spec_name=spec_name,
        params=dict(params),
        carried=carried,
        state=RunState.PENDING,
        **recorded,
    )
    run_id = str(run.pk)
    transaction.on_commit(lambda: binding.backend.enqueue(run_id), using=alias, robust=True)
    return run_id


def _stored_key(value: Any, path: str) -> File:
    """A stand-in ``File`` for the shape check, once ``value`` is a key storage holds."""
    if not isinstance(value, str):
        raise TypeError(
            f"The file parameter {path!r} takes a storage key, a string, and was given a "
            f"{type(value).__name__}. Save the upload with default_storage and pass its name."
        )
    try:
        held = default_storage.exists(value)
    except SuspiciousFileOperation as error:
        raise TypeError(
            f"The file parameter {path!r} names {value!r}, which default_storage refuses: {error}"
        ) from error
    if not held:
        raise TypeError(
            f"The file parameter {path!r} names {value!r}, which default_storage does not hold."
        )
    return File(None, name=value)


def _require_json_round_trip(values: Mapping[str, Any], label: str) -> None:
    """Refuse a value that JSON would change or cannot carry, naming its key."""
    for key, value in values.items():
        if not isinstance(key, str):
            raise TypeError(f"The {label} key {key!r} is not a string, and JSON keys are.")
        try:
            storable_json(key)
            restored = json.loads(storable_json(value))
        except (TypeError, ValueError) as error:
            raise TypeError(f"The {label} {key!r} is not JSON: {error}") from error
        if restored != value:
            raise TypeError(
                f"The {label} {key!r} changes on its way through JSON ({value!r} comes back "
                f"as {restored!r}). Pass the form a JSON body would carry."
            )
