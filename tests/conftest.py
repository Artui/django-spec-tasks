from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.core.files.storage import Storage, default_storage

from django_spec_tasks.binding.task_binding import TaskBinding


@pytest.fixture(autouse=True)
def restore_the_binding_registry() -> Iterator[None]:
    """A snapshot, never a clear: bindings from autodiscovery and module level stay known."""
    registered = dict(TaskBinding._registered)
    yield
    TaskBinding._registered.clear()
    TaskBinding._registered.update(registered)


@pytest.fixture
def storage(settings: Any, tmp_path: Path) -> Storage:
    """``default_storage`` on a directory of this test's, so a file it saves opens for real."""
    settings.STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": str(tmp_path)},
        },
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
    return default_storage
