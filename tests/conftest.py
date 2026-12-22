from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.core.files.storage import Storage, default_storage
from django.db import models
from django.test.utils import isolate_apps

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


@pytest.fixture
def keyed_child() -> Iterator[Callable[..., Any]]:
    """A user seen as an unsaved multi-table child whose own primary key is ``own``."""
    user_model = get_user_model()
    with isolate_apps("tests.testapp"):

        class KeyedChild(user_model):
            own = models.AutoField(primary_key=True)
            user_ptr = models.OneToOneField(
                user_model, models.CASCADE, parent_link=True, related_name="+"
            )

            class Meta:
                app_label = "testapp"

        def build(user: Any, *, own: int) -> Any:
            columns = [field.attname for field in user_model._meta.concrete_fields]
            values = {column: getattr(user, column) for column in columns}
            return KeyedChild(own=own, user_ptr_id=user.pk, **values)

        yield build
