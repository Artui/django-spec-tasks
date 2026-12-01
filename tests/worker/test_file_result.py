from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import pytest
from django.core.files.storage import Storage
from django_service_specs import (
    FilePresenter,
    FileResult,
    SelectorKind,
    SelectorSpec,
    ServiceSpec,
    Unrestricted,
)

from django_spec_tasks.models.spec_run import SpecRun
from django_spec_tasks.types.run_state import RunState
from django_spec_tasks.worker.run_spec import run_spec

pytestmark = pytest.mark.django_db

_PDF = b"%PDF-1.7 " + bytes(range(256)) * 40


def _report(content: Any = _PDF, **presenter: Any) -> SelectorSpec:
    return SelectorSpec(
        kind=SelectorKind.RETRIEVE,
        selector=lambda: content,
        presenter=FilePresenter("application/pdf", **({"filename": "report.pdf"} | presenter)),
        permissions=[Unrestricted()],
    )


def _ran(make_run: Callable[..., SpecRun], spec: Any, **binding: Any) -> SpecRun:
    run = make_run(spec, **binding)
    run_spec(str(run.pk))
    run.refresh_from_db()
    return run


def test_a_file_result_is_saved_under_the_run_and_its_key_opens_the_same_bytes(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    run = _ran(make_run, _report())
    assert run.state == RunState.SUCCEEDED
    stored = run.output["file"]
    assert stored["key"].startswith(f"django_spec_tasks/{run.pk}/")
    assert stored["key"].endswith(".pdf")
    assert stored == {
        "key": stored["key"],
        "filename": "report.pdf",
        "content_type": "application/pdf",
        "size": len(_PDF),
    }
    with storage.open(stored["key"]) as saved:
        assert saved.read() == _PDF


def test_max_output_bytes_bounds_the_json_and_never_the_file(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    run = _ran(make_run, _report(), max_output_bytes=400)
    assert len(_PDF) > 400
    assert run.state == RunState.SUCCEEDED
    assert run.output["file"]["size"] == len(_PDF)


def test_the_json_of_a_file_is_still_bounded(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    run = _ran(make_run, _report(), max_output_bytes=20)
    assert run.state == RunState.OUTPUT_TOO_LARGE
    assert run.refusal_detail["limit"] == 20


def test_a_file_object_or_chunks_are_saved_whole(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    for content in (io.BytesIO(_PDF), iter([_PDF[:100], _PDF[100:]])):
        run = _ran(make_run, _report(content))
        with storage.open(run.output["file"]["key"]) as saved:
            assert saved.read() == _PDF


def test_a_result_naming_itself_keeps_its_name_and_type(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    result = FileResult(b"a,b\n", filename="rows.csv", content_type="text/csv")
    run = _ran(make_run, _report(result))
    assert run.output["file"]["filename"] == "rows.csv"
    assert run.output["file"]["content_type"] == "text/csv"
    assert run.output["file"]["key"].endswith(".csv")


def test_a_service_whose_output_selector_presents_a_file_saves_it(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    spec = ServiceSpec(
        service=lambda: None,
        output_selector_spec=_report().derive(permissions=None),
        permissions=[Unrestricted()],
    )
    run = _ran(make_run, spec)
    assert run.state == RunState.SUCCEEDED
    with storage.open(run.output["file"]["key"]) as saved:
        assert saved.read() == _PDF


def test_a_retrieve_finding_nothing_saves_nothing(
    make_run: Callable[..., SpecRun], storage: Storage
) -> None:
    run = _ran(make_run, _report(None))
    assert run.state == RunState.SUCCEEDED
    assert run.kind == "not_found"
    assert run.output is None
