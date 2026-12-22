from __future__ import annotations

from django.core.exceptions import ImproperlyConfigured
from django_service_specs import (
    PoolSeeds,
    SelectorSpec,
    ServiceSpec,
    SpecSource,
    check_seeds,
    file_output,
)


def refuse_unrunnable_spec(
    binding_name: str,
    spec_name: str,
    spec: ServiceSpec | SelectorSpec | SpecSource,
    pool_seeds: PoolSeeds,
) -> None:
    """Raise ``ImproperlyConfigured``, naming both, for a declaration that cannot hold."""
    try:
        file_output(spec)
        check_seeds(spec, pool_seeds=pool_seeds)
    except ImproperlyConfigured as error:
        raise ImproperlyConfigured(
            f"TaskBinding {binding_name!r} cannot run spec {spec_name!r}: {error}"
        ) from error
