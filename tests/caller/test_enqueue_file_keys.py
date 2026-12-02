from __future__ import annotations

from typing import Any

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.db import transaction
from django_service_specs import InvalidArguments

from django_spec_tasks.binding.task_binding import TaskBinding
from django_spec_tasks.caller.enqueue import enqueue
from django_spec_tasks.models.spec_run import SpecRun
from tests.caller.conftest import RecordingBackend

pytestmark = pytest.mark.django_db(transaction=True)

_GONE = "uploads/gone.csv"


@pytest.fixture
def key(storage: Storage) -> str:
    return storage.save("uploads/orders.csv", ContentFile(b"id\n7\n"))


def _params(key: str) -> dict[str, dict[str, Any]]:
    return {
        "upload": {"attachment": key},
        "uploads": {"attachments": [key, key]},
        "nested_upload": {"rows": [{"doc": key}, {"doc": key}]},
        "object_upload": {"meta": {"doc": key}},
    }


@pytest.mark.parametrize("spec_name", ["upload", "uploads", "nested_upload", "object_upload"])
def test_a_key_default_storage_holds_is_stored_as_given(
    binding: TaskBinding, backend: RecordingBackend, user: Any, key: str, spec_name: str
) -> None:
    params = _params(key)[spec_name]
    with transaction.atomic():
        run_id = enqueue(binding, spec_name, params, actor=user)
    assert SpecRun.objects.get(pk=run_id).params == params
    assert backend.sent == [run_id]


MISSING = [
    pytest.param("upload", {"attachment": _GONE}, "'attachment'", id="top"),
    pytest.param("uploads", {"attachments": ["KEY", _GONE]}, "'attachments[1]'", id="array"),
    pytest.param(
        "nested_upload", {"rows": [{"doc": "KEY"}, {"doc": _GONE}]}, "'rows[1].doc'", id="rows"
    ),
    pytest.param("object_upload", {"meta": {"doc": _GONE}}, "'meta.doc'", id="fields"),
]


def _with_key(value: Any, key: str) -> Any:
    if isinstance(value, dict):
        return {name: _with_key(item, key) for name, item in value.items()}
    if isinstance(value, list):
        return [_with_key(item, key) for item in value]
    return key if value == "KEY" else value


@pytest.mark.parametrize(("spec_name", "params", "path"), MISSING)
def test_a_missing_key_is_refused_naming_its_path(
    binding: TaskBinding,
    backend: RecordingBackend,
    user: Any,
    key: str,
    spec_name: str,
    params: dict[str, Any],
    path: str,
) -> None:
    with transaction.atomic(), pytest.raises(TypeError) as refused:
        enqueue(binding, spec_name, _with_key(params, key), actor=user)
    assert path in str(refused.value)
    assert repr(_GONE) in str(refused.value)
    assert "default_storage" in str(refused.value)
    assert not SpecRun.objects.exists()
    assert backend.sent == []


@pytest.mark.parametrize(
    "value", [7, b"uploads/orders.csv", ContentFile(b"raw"), ["uploads/orders.csv"]]
)
def test_a_file_parameter_takes_a_key_and_nothing_else(
    binding: TaskBinding, user: Any, storage: Storage, value: Any
) -> None:
    with pytest.raises(TypeError) as refused:
        enqueue(binding, "upload", {"attachment": value}, actor=user)
    assert "'attachment'" in str(refused.value)
    assert "storage key" in str(refused.value)
    assert not SpecRun.objects.exists()


@pytest.mark.parametrize("unsafe", ["../outside.csv", "/etc/passwd"])
def test_a_key_storage_refuses_to_look_up_is_refused_naming_its_path(
    binding: TaskBinding, user: Any, storage: Storage, unsafe: str
) -> None:
    with pytest.raises(TypeError) as refused:
        enqueue(binding, "object_upload", {"meta": {"doc": unsafe}}, actor=user)
    assert "'meta.doc'" in str(refused.value)
    assert repr(unsafe) in str(refused.value)
    assert not SpecRun.objects.exists()


@pytest.mark.parametrize(
    ("spec_name", "params"),
    [
        pytest.param("upload", {}, id="absent"),
        pytest.param("nested_upload", {"rows": []}, id="no-rows"),
    ],
)
def test_a_spec_given_no_file_enqueues(
    binding: TaskBinding, user: Any, storage: Storage, spec_name: str, params: dict[str, Any]
) -> None:
    run_id = enqueue(binding, spec_name, params, actor=user)
    assert SpecRun.objects.get(pk=run_id).params == params


@pytest.mark.parametrize(
    ("spec_name", "params"),
    [
        pytest.param("upload", {"attachment": None}, id="null"),
        pytest.param("uploads", {"attachments": "uploads/orders.csv"}, id="not-an-array"),
        pytest.param("nested_upload", {"rows": ["uploads/orders.csv"]}, id="row-not-an-object"),
        pytest.param("object_upload", {"meta": "uploads/orders.csv"}, id="not-an-object"),
    ],
)
def test_a_shape_the_kernel_refuses_is_left_to_it(
    binding: TaskBinding, user: Any, key: str, spec_name: str, params: dict[str, Any]
) -> None:
    with pytest.raises(InvalidArguments):
        enqueue(binding, spec_name, params, actor=user)
