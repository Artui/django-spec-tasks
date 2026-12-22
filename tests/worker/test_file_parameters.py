from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from django import forms
from django.core.files import File
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, Storage
from django_service_specs import FormValidator, Parameter, Parameters, ServiceSpec, Unrestricted

from django_spec_tasks.models.spec_run import SpecRun
from django_spec_tasks.types.run_state import RunState
from django_spec_tasks.worker.run_spec import run_spec

pytestmark = pytest.mark.django_db


def _recording(seen: list[Any], *, fails: bool = False) -> Callable[..., None]:
    def service(**arguments: Any) -> None:
        seen.append(arguments)
        if fails:
            raise RuntimeError("the service failed")

    return service


def _saved(storage: Storage, name: str, content: bytes) -> str:
    return storage.save(name, ContentFile(content))


def _ran(make_run: Callable[..., SpecRun], spec: ServiceSpec, params: dict[str, Any]) -> SpecRun:
    run = make_run(spec, params=params)
    run_spec(str(run.pk))
    run.refresh_from_db()
    return run


def test_a_key_reaches_the_service_as_an_opened_file_closed_after_the_run(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    key = _saved(storage, "uploads/orders.csv", b"id\n7\n")
    seen: list[Any] = []
    spec = ServiceSpec(
        service=lambda attachment: seen.append((attachment, attachment.read())),
        permissions=[Unrestricted()],
        reads=Parameters.of(Parameter("attachment", "file", required=True)),
    )
    run = _ran(make_run, spec, {"attachment": key})
    assert run.state == RunState.SUCCEEDED
    [(attachment, content)] = seen
    assert isinstance(attachment, File)
    assert content == b"id\n7\n"
    assert attachment.closed
    assert run.params == {"attachment": key}


class _UploadForm(forms.Form):
    attachment = forms.FileField()


def test_a_form_validator_is_handed_the_file_in_the_parameters_place(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    key = _saved(storage, "uploads/form.txt", b"form bytes")
    seen: list[Any] = []

    def service(data: Any) -> None:
        seen.append((data["attachment"], data["attachment"].read()))

    spec = ServiceSpec(
        service=service, permissions=[Unrestricted()], validator=FormValidator(_UploadForm)
    )
    run = _ran(make_run, spec, {"attachment": key})
    assert run.state == RunState.SUCCEEDED, run.traceback
    [(attachment, content)] = seen
    assert content == b"form bytes"
    assert attachment.closed


def test_every_nested_key_is_opened_and_closed(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    keys = [_saved(storage, f"uploads/{n}.txt", n.encode()) for n in ("a", "b", "c", "d")]
    seen: list[Any] = []
    spec = ServiceSpec(
        service=_recording(seen),
        permissions=[Unrestricted()],
        reads=Parameters.of(
            Parameter("attachments", "array", items="file", items_nullable=True),
            Parameter("rows", "array", items=Parameters.of(Parameter("doc", "file"))),
            Parameter("meta", "object", fields=Parameters.of(Parameter("doc", "file"))),
            Parameter("note", "string"),
        ),
    )
    params = {
        "attachments": [keys[0], None],
        "rows": [{"doc": keys[1]}, {"doc": keys[2]}],
        "meta": {"doc": keys[3]},
        "note": keys[0],
    }
    run = _ran(make_run, spec, params)
    assert run.state == RunState.SUCCEEDED, run.traceback
    [arguments] = seen
    opened = [
        arguments["attachments"][0],
        arguments["rows"][0]["doc"],
        arguments["rows"][1]["doc"],
        arguments["meta"]["doc"],
    ]
    assert [file.name.endswith(key) for file, key in zip(opened, keys, strict=True)] == [True] * 4
    assert all(isinstance(file, File) and file.closed for file in opened)
    assert arguments["attachments"][1] is None
    assert arguments["note"] == keys[0]


def test_the_files_are_closed_when_the_service_raises(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    key = _saved(storage, "uploads/boom.txt", b"boom")
    seen: list[Any] = []
    spec = ServiceSpec(
        service=_recording(seen, fails=True),
        permissions=[Unrestricted()],
        reads=Parameters.of(Parameter("attachment", "file")),
    )
    run = _ran(make_run, spec, {"attachment": key})
    assert run.state == RunState.FAILED
    assert seen[0]["attachment"].closed


def test_a_key_gone_by_the_time_the_worker_runs_fails_the_run(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    seen: list[Any] = []
    spec = ServiceSpec(
        service=_recording(seen),
        permissions=[Unrestricted()],
        reads=Parameters.of(Parameter("attachment", "file")),
    )
    run = _ran(make_run, spec, {"attachment": "uploads/deleted.txt"})
    assert run.state == RunState.FAILED
    assert "deleted.txt" in run.traceback
    assert seen == []


def test_a_file_opened_before_a_later_one_fails_to_open_is_closed(
    make_run: Callable[..., SpecRun], storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _saved(storage, "uploads/first.txt", b"first")
    opened: list[File] = []
    real_open = FileSystemStorage.open

    def open_then_record(self: Storage, name: str, mode: str = "rb") -> File:
        file = real_open(self, name, mode)
        opened.append(file)
        return file

    monkeypatch.setattr(FileSystemStorage, "open", open_then_record)
    spec = ServiceSpec(
        service=lambda **_: None,
        permissions=[Unrestricted()],
        reads=Parameters.of(Parameter("attachments", "array", items="file")),
    )
    run = _ran(make_run, spec, {"attachments": [key, "uploads/missing.txt"]})
    assert run.state == RunState.FAILED
    assert len(opened) == 1
    assert opened[0].name.endswith(key)
    assert opened[0].closed
