from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django_service_specs import ServiceSpec, Unrestricted

from django_spec_tasks.models.spec_run import SpecRun
from django_spec_tasks.types.run_state import RunState
from django_spec_tasks.worker.run_spec import run_spec

pytestmark = pytest.mark.django_db(transaction=True)

APP = "django_spec_tasks"


def _migrate(name: str) -> Any:
    executor = MigrationExecutor(connection)
    executor.migrate([(APP, name)])
    return executor.loader.project_state([(APP, name)]).apps.get_model(APP, "SpecRun")


@pytest.fixture
def before() -> Iterator[Any]:
    """``SpecRun`` as 0.5.0 had it, on its schema; the newest schema is back afterwards."""
    newest = MigrationExecutor(connection).loader.graph.leaf_nodes(APP)[0][1]
    yield _migrate("0002_text_columns")
    _migrate(newest)


@pytest.mark.parametrize("system", [True, False], ids=["system", "user"])
def test_a_row_written_before_the_column_runs_as_it_did(
    before: Any, make_run: Callable[..., SpecRun], system: bool
) -> None:
    user = get_user_model().objects.create(username="ada")
    seen: list[Any] = []
    spec = ServiceSpec(service=lambda user: seen.append(user), permissions=[Unrestricted()])
    actor_pk = None if system else str(user.pk)
    old = before(binding="old", spec_name="operation", params={}, actor_pk=actor_pk)
    old.save()

    _migrate("0003_specrun_people")
    named = make_run(spec)
    SpecRun.objects.filter(pk=old.pk).update(binding=named.binding)
    run_spec(str(old.pk))

    run = SpecRun.objects.get(pk=old.pk)
    assert run.state == RunState.SUCCEEDED
    assert run.people is None
    assert seen == [None if system else user]
