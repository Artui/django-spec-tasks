from __future__ import annotations

from django.core.exceptions import ImproperlyConfigured
from django_service_specs import SelectorSpec, ServiceSpec, SpecSource, file_output


def refuse_unservable_file(
    binding_name: str, spec_name: str, spec: ServiceSpec | SelectorSpec | SpecSource
) -> None:
    """Raise ``ImproperlyConfigured`` for a file no transport serves, naming binding and spec."""
    try:
        file_output(spec)
    except ImproperlyConfigured as error:
        raise ImproperlyConfigured(
            f"TaskBinding {binding_name!r} cannot run spec {spec_name!r}: {error}"
        ) from error
