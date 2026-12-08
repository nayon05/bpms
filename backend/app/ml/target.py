"""Target-definition vocabulary and spec validation (PURE: no pandas, DB or framework imports).

A target is defined by STRUCTURED data, never by executable text. No default definition exists:
the business has not confirmed how demand is measured/derived (CLAUDE.md section 6).
"""
import math
from enum import StrEnum
from typing import Any

MEASURE_COLUMNS = ("received_from_grid_mw", "local_generation_mw", "loadshed_mw", "demand_mw", "loss_mw")
MAX_TERMS = len(MEASURE_COLUMNS)


class SpecError(ValueError):
    pass


class SourceSemantics(StrEnum):
    MEASURED = "MEASURED"
    OPERATOR_ENTERED = "OPERATOR_ENTERED"
    DERIVED = "DERIVED"


class FeederAggregation(StrEnum):
    SUM = "SUM"    # feeder values are independent contributions to the PBS
    MEAN = "MEAN"  # feeder values are repeated PBS-wide totals (averaged)
    MAX = "MAX"    # feeder values are repeated PBS-wide totals (largest taken)


class HourConvention(StrEnum):
    HOUR_BEGINNING = "HOUR_BEGINNING"  # entry_hour h = interval [h:00, h+1:00)
    HOUR_ENDING = "HOUR_ENDING"        # entry_hour h = interval [h-1:00, h:00)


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
            if isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c) or c == 0 or abs(c) > 1000:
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


def check_semantics(source_semantics: str, spec: dict[str, Any]) -> None:
    """A directly measured/entered target is one column; a derived target is a combination of columns."""
    kind = validate_spec(spec)["type"]
    if source_semantics in (SourceSemantics.MEASURED.value, SourceSemantics.OPERATOR_ENTERED.value) and kind != "COLUMN":
        raise SpecError(f"{source_semantics} targets must use a single COLUMN spec")
    if source_semantics == SourceSemantics.DERIVED.value and kind != "LINEAR":
        raise SpecError("DERIVED targets must use a LINEAR spec")
