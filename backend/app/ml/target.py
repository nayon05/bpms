"""Target-definition vocabulary and spec validation (PURE: no pandas, DB or framework imports).

A target is defined by STRUCTURED data, never by executable text. No default definition exists:
the business has not confirmed how demand is measured/derived (CLAUDE.md section 6).
"""

import math
from enum import StrEnum
from typing import Any

MEASURE_COLUMNS = (
    "received_from_grid_mw",
    "local_generation_mw",
    "loadshed_mw",
    "demand_mw",
    "loss_mw",
)
MAX_TERMS = len(MEASURE_COLUMNS)

# The official demand (CLAUDE.md section 6; approved 2026-11-25): Local Generation + Received from Grid + Load Shed + Loss, a DERIVED
# target over the four components. Creating it is the job of an authorised user; approving it stays a SUPER_ADMIN action.
OFFICIAL_DEMAND_SPEC: dict[str, Any] = {
    "type": "LINEAR",
    "terms": [
        {"column": "local_generation_mw", "coefficient": 1},
        {"column": "received_from_grid_mw", "coefficient": 1},
        {"column": "loadshed_mw", "coefficient": 1},
        {"column": "loss_mw", "coefficient": 1},
    ],
}
OFFICIAL_DEMAND_SEMANTICS = "DERIVED"
# DEM-1: demand_mw holds operator-entered history (ENTERED) next to server-derived values (DERIVED). A target that reads it would mix
# the two silently (on the development data the derived value is about 0.93 x the entered one), so no target may use it: not as a
# COLUMN and not as a LINEAR term. Use OFFICIAL_DEMAND_SPEC, which reads only the components.
MIXED_SOURCE_COLUMNS = ("demand_mw",)
MIXED_DEMAND_MESSAGE = (
    "demand_mw cannot be used in a target: it mixes historical operator-entered demand with server-derived demand (DEM-1). "
    "Use the official demand, a DERIVED LINEAR target: local_generation_mw + received_from_grid_mw + loadshed_mw + loss_mw"
)


class SpecError(ValueError):
    pass


class SourceSemantics(StrEnum):
    MEASURED = "MEASURED"
    OPERATOR_ENTERED = "OPERATOR_ENTERED"
    DERIVED = "DERIVED"


class FeederAggregation(StrEnum):
    SUM = "SUM"  # feeder values are independent contributions to the PBS
    MEAN = "MEAN"  # feeder values are repeated PBS-wide totals (averaged)
    MAX = "MAX"  # feeder values are repeated PBS-wide totals (largest taken)


class HourConvention(StrEnum):
    HOUR_BEGINNING = "HOUR_BEGINNING"  # entry_hour h = interval [h:00, h+1:00)
    HOUR_ENDING = "HOUR_ENDING"  # entry_hour h = interval [h-1:00, h:00)


# U-1 / U-2 (docs/decisions.md, 2026-12-09): every entry hour, legacy and new, is HOUR_BEGINNING, and the operational schedule's
# convention is authoritative. A target definition may therefore not reinterpret entries as hour-ending: HOUR_ENDING stays in the
# vocabulary only so that an old row remains readable; it is refused for new definitions, approvals, exploration and training.
DECIDED_HOUR_CONVENTION = HourConvention.HOUR_BEGINNING
ALLOWED_HOUR_CONVENTIONS: tuple[HourConvention, ...] = (DECIDED_HOUR_CONVENTION,)


def check_hour_convention(value: str | None) -> None:
    """Raise SpecError unless value is None (not recorded) or the decided convention."""
    if value is not None and value != DECIDED_HOUR_CONVENTION.value:
        raise SpecError(
            f"hour_convention must be {DECIDED_HOUR_CONVENTION.value}: entry hours are hour-beginning "
            f"(decisions U-1 and U-2); {value} would reinterpret them"
        )


class TargetStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    RETIRED = "RETIRED"


def validate_spec(spec: Any) -> dict[str, Any]:
    """Return a normalized spec or raise SpecError.

    {"type": "COLUMN", "column": "<measure>"}
    {"type": "LINEAR", "terms": [{"column": "<measure>", "coefficient": <number>}, ...]}
    """
    if not isinstance(spec, dict):
        raise SpecError("spec must be an object")
    kind = spec.get("type")
    if kind == "COLUMN":
        if set(spec) != {"type", "column"}:
            raise SpecError("COLUMN spec allows only 'type' and 'column'")
        _check_column(spec["column"])
        return {"type": "COLUMN", "column": spec["column"]}
    if kind == "LINEAR":
        if set(spec) != {"type", "terms"}:
            raise SpecError("LINEAR spec allows only 'type' and 'terms'")
        terms = spec["terms"]
        if not isinstance(terms, list) or not 1 <= len(terms) <= MAX_TERMS:
            raise SpecError(f"terms must be a list of 1 to {MAX_TERMS} items")
        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for t in terms:
            if not isinstance(t, dict) or set(t) != {"column", "coefficient"}:
                raise SpecError("each term needs exactly 'column' and 'coefficient'")
            _check_column(t["column"])
            if t["column"] in seen:
                raise SpecError(f"column used twice: {t['column']}")
            seen.add(t["column"])
            c = t["coefficient"]
            if (
                isinstance(c, bool)
                or not isinstance(c, (int, float))
                or not math.isfinite(c)
                or c == 0
                or abs(c) > 1000
            ):
                raise SpecError("coefficient must be a finite non-zero number with |value| <= 1000")
            out.append({"column": t["column"], "coefficient": c})
        return {"type": "LINEAR", "terms": out}
    raise SpecError("spec.type must be COLUMN or LINEAR")


def _check_column(name: Any) -> None:
    if name not in MEASURE_COLUMNS:
        raise SpecError(f"unknown column {name!r}; allowed: {', '.join(MEASURE_COLUMNS)}")


def required_columns(spec: dict[str, Any]) -> list[str]:
    s = validate_spec(spec)
    return [s["column"]] if s["type"] == "COLUMN" else [t["column"] for t in s["terms"]]


def check_no_mixed_demand(spec: Any) -> None:
    """Raise SpecError when the (valid) spec reads a column whose values mix entered and derived data (MIXED_SOURCE_COLUMNS).
    Applied on create, update, approval, the training gate and the dataset build; existing rows stay readable."""
    if any(c in MIXED_SOURCE_COLUMNS for c in required_columns(spec)):
        raise SpecError(MIXED_DEMAND_MESSAGE)


def check_semantics(source_semantics: str, spec: dict[str, Any]) -> None:
    """A directly measured/entered target is one column; a derived target is a combination of columns. No target may read a
    mixed-source column (check_no_mixed_demand)."""
    kind = validate_spec(spec)["type"]
    check_no_mixed_demand(spec)
    if (
        source_semantics in (SourceSemantics.MEASURED.value, SourceSemantics.OPERATOR_ENTERED.value)
        and kind != "COLUMN"
    ):
        raise SpecError(f"{source_semantics} targets must use a single COLUMN spec")
    if source_semantics == SourceSemantics.DERIVED.value and kind != "LINEAR":
        raise SpecError("DERIVED targets must use a LINEAR spec")
