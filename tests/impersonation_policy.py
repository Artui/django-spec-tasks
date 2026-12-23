from __future__ import annotations

from typing import Any

POLICY = "tests.impersonation_policy.staff_may_impersonate_customers"


def staff_may_impersonate_customers(actor: Any, subject: Any) -> bool:
    return actor.is_staff and not subject.is_staff
