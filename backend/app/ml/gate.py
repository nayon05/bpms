"""The production-training gate (PURE). Phase 8/9 training code MUST call assert_trainable()."""

from typing import Any, TypeVar

from app.core.exceptions import Conflict
from app.ml.target import (
    FeederAggregation,
    HourConvention,
    SpecError,
    TargetStatus,
    check_hour_convention,
    check_no_mixed_demand,
    validate_spec,
)


T = TypeVar("T")


def assert_trainable(target: Any) -> None:
    """Raise Conflict unless the target definition is approved AND completely specified."""
    if target is None:
        raise Conflict(
            "No target definition: production training requires an APPROVED target definition"
        )
    if target.status != TargetStatus.APPROVED.value:
        raise Conflict(
            f"Target definition #{target.id} is {target.status}; production training requires APPROVED"
        )
    missing = [
        f
        for f in ("approved_by", "approved_at", "approval_note", "hour_convention")
        if getattr(target, f, None) in (None, "")
    ]
    if missing:
        raise Conflict(
            f"Target definition #{target.id} lacks approval metadata: {', '.join(missing)}"
        )
    try:
        validate_spec(target.spec)
        check_no_mixed_demand(
            target.spec
        )  # DEM-1: an old approved demand_mw target is never trained
        HourConvention(target.hour_convention)
        check_hour_convention(target.hour_convention)
        FeederAggregation(target.feeder_aggregation)
    except (SpecError, ValueError) as exc:
        raise Conflict(f"Target definition #{target.id} is invalid: {exc}") from exc
    if not target.eligible_statuses:
        raise Conflict(f"Target definition #{target.id} has no eligible statuses")


def require_trainable(target: T | None) -> T:
    """assert_trainable(), returning the (now known non-None) definition so type checkers can narrow it."""
    assert_trainable(target)
    assert target is not None  # unreachable: assert_trainable raises Conflict for None
    return target
