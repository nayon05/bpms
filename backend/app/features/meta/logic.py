"""Which server settings the browser may know about. PURE: no framework imports.

An explicit ALLOWLIST: a setting is exposed only if it is named here, and only because the UI
needs it to behave correctly (what to offer, how to batch requests). Secrets, connection strings,
token lifetimes, CORS origins, file locations and worker tuning are never listed, so adding a new
setting can never leak it by accident.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

PUBLIC_SETTINGS: tuple[str, ...] = (
    "business_timezone",
    "allow_demand_entry",
    "bulk_entry_max_items",
    "target_approval_require_distinct_user",
)


def build_meta(settings: Any, report_default_statuses: Sequence[str], eligibility_policy_version: int) -> dict[str, object]:
    """Copy exactly the allowlisted settings (lists are copied: callers cannot mutate settings), plus the D-02 eligibility
    policy in force (read from the database by the caller; it is not a setting)."""
    out: dict[str, object] = {}
    for name in PUBLIC_SETTINGS:
        value = getattr(settings, name)
        out[name] = list(value) if isinstance(value, (list, tuple)) else value
    out["report_default_statuses"] = list(report_default_statuses)
    out["eligibility_policy_version"] = eligibility_policy_version
    return out
