from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from django.core.files import File
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django_service_specs import FileResult, Parameters

Swap = Callable[[Any, str], Any]


def swap_file_keys(
    parameters: Parameters, values: Mapping[str, Any], swap: Swap, prefix: str = ""
) -> dict[str, Any]:
    """``values`` with each file parameter's value, at any depth, as ``swap(value, path)``."""
    swapped = dict(values)
    for parameter in parameters:
        if parameter.name not in values:
            continue
        path = f"{prefix}{parameter.name}"
        value = values[parameter.name]
        if parameter.type == "array" and isinstance(value, list):
            items = parameter.items
            kind, fields = ("object", items) if isinstance(items, Parameters) else (items, None)
            swapped[parameter.name] = [
                _swapped(kind, fields, element, swap, f"{path}[{index}]")
                for index, element in enumerate(value)
            ]
        else:
            swapped[parameter.name] = _swapped(parameter.type, parameter.fields, value, swap, path)
    return swapped


def _swapped(kind: Any, fields: Any, value: Any, swap: Swap, path: str) -> Any:
    if value is None:
        return value
    if kind == "file":
        return swap(value, path)
    if isinstance(fields, Parameters) and isinstance(value, Mapping):
        return swap_file_keys(fields, value, swap, f"{path}.")
    return value


def save_file_result(run_id: str, result: FileResult) -> dict[str, Any]:
    """Save ``result`` with ``default_storage`` under the run's id, and describe what was saved."""
    name = f"django_spec_tasks/{run_id}/{result.filename}"
    stream: Any = result.content
    if hasattr(stream, "read"):
        try:
            key = default_storage.save(name, File(stream))
        finally:
            result.close()
        size = default_storage.size(key)
    else:
        content = result.read()
        key = default_storage.save(name, ContentFile(content))
        size = len(content)
    return {
        "key": key,
        "filename": result.filename,
        "content_type": result.content_type,
        "size": size,
    }
