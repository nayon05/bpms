from types import SimpleNamespace as NS

import pytest

from app.core.exceptions import Conflict
from app.ml.gate import assert_trainable, require_trainable
from app.ml.target import ALLOWED_HOUR_CONVENTIONS, SpecError, check_hour_convention, check_semantics, required_columns, validate_spec


def test_valid_specs() -> None:
    assert validate_spec({"type": "COLUMN", "column": "demand_mw"}) == {"type": "COLUMN", "column": "demand_mw"}
    lin = {"type": "LINEAR", "terms": [{"column": "received_from_grid_mw", "coefficient": 1},
                                       {"column": "loadshed_mw", "coefficient": -0.5}]}
    assert validate_spec(lin) == lin
    assert required_columns(lin) == ["received_from_grid_mw", "loadshed_mw"]


def test_invalid_specs_are_rejected() -> None:
    bad = [
        None, "received + local", {"type": "EXPR", "expr": "received + local"},
        {"type": "COLUMN", "column": "voltage"}, {"type": "COLUMN", "column": "demand_mw", "extra": 1},
        {"type": "LINEAR", "terms": []},
        {"type": "LINEAR", "terms": [{"column": "demand_mw", "coefficient": 0}]},
        {"type": "LINEAR", "terms": [{"column": "demand_mw", "coefficient": float("nan")}]},
        {"type": "LINEAR", "terms": [{"column": "demand_mw", "coefficient": True}]},
        {"type": "LINEAR", "terms": [{"column": "demand_mw", "coefficient": 5000}]},
        {"type": "LINEAR", "terms": [{"column": "demand_mw", "coefficient": 1}, {"column": "demand_mw", "coefficient": 1}]},
        {"type": "LINEAR", "terms": [{"column": "demand_mw"}]},
        {"type": "LINEAR", "terms": [{"column": c, "coefficient": 1} for c in
                                     ("received_from_grid_mw", "local_generation_mw", "loadshed_mw", "demand_mw", "x")]},
    ]
    for spec in bad:
        with pytest.raises(SpecError):
            validate_spec(spec)


def target(**kw):  # type: ignore[no-untyped-def]
    base = dict(id=7, status="APPROVED", approved_by=1, approved_at="2026-01-01", approval_note="Signed off by ops",
                hour_convention="HOUR_BEGINNING", spec={"type": "COLUMN", "column": "demand_mw"},
                feeder_aggregation="SUM", eligible_statuses=["APPROVED"])
    base.update(kw)
    return NS(**base)


def test_gate_accepts_only_complete_approved_targets() -> None:
    assert_trainable(target())
    for bad in (None, target(status="DRAFT"), target(status="RETIRED"), target(approved_by=None),
                target(approval_note=""), target(hour_convention=None), target(spec={"type": "EXPR"}),
                target(feeder_aggregation="MEDIAN"), target(hour_convention="MIDNIGHT"), target(hour_convention="HOUR_ENDING"),
                target(eligible_statuses=[])):
        with pytest.raises(Conflict):
            assert_trainable(bad)


def test_require_trainable_returns_the_same_object_and_refuses_the_rest() -> None:
    ok = target()
    assert require_trainable(ok) is ok
    for bad in (None, target(status="DRAFT"), target(status="RETIRED"), target(approved_by=None)):
        with pytest.raises(Conflict):
            require_trainable(bad)


def test_workers_and_registry_use_the_narrowing_gate() -> None:
    # Both worker handlers and promotion/rollback must go through the gate; a plain db.get() would skip it.
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "app"
    tasks = (root / "ml" / "tasks.py").read_text()
    registry = (root / "features" / "forecasting" / "registry_service.py").read_text()
    assert tasks.count("require_trainable(db.get(TargetDefinition") == 2
    assert "require_trainable(db.get(TargetDefinition, mv.target_definition_id))" in registry


def test_semantics_must_match_spec_shape() -> None:
    col = {"type": "COLUMN", "column": "demand_mw"}
    lin = {"type": "LINEAR", "terms": [{"column": "demand_mw", "coefficient": 1}]}
    check_semantics("MEASURED", col)
    check_semantics("OPERATOR_ENTERED", col)
    check_semantics("DERIVED", lin)
    for sem, spec in (("MEASURED", lin), ("OPERATOR_ENTERED", lin), ("DERIVED", col)):
        with pytest.raises(SpecError):
            check_semantics(sem, spec)


def test_only_the_decided_hour_convention_is_allowed() -> None:
    """U-1/U-2: entry hours are hour-beginning; a target may not reinterpret them as hour-ending."""
    assert [c.value for c in ALLOWED_HOUR_CONVENTIONS] == ["HOUR_BEGINNING"]
    check_hour_convention(None)
    check_hour_convention("HOUR_BEGINNING")
    with pytest.raises(SpecError, match="U-1"):
        check_hour_convention("HOUR_ENDING")
