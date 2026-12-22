from __future__ import annotations

from django_spec_tasks import admin, checks
from django_spec_tasks.admin.spec_run_admin import SpecRunAdmin
from django_spec_tasks.checks.check_spec_run_on_default_alias import (
    check_spec_run_on_default_alias,
)


def test_the_paths_of_0_5_0_still_hold_their_names() -> None:
    assert admin.SpecRunAdmin is SpecRunAdmin
    assert checks.check_spec_run_on_default_alias is check_spec_run_on_default_alias


def test_each_old_path_declares_its_name() -> None:
    # Without ``__all__`` mypy and pyright refuse the import, and nothing here would notice.
    assert admin.__all__ == ["SpecRunAdmin"]
    assert checks.__all__ == ["check_spec_run_on_default_alias"]
