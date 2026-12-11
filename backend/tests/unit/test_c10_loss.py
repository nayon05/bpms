"""C10: system loss (loss_mw) and the approved demand formula, exercised on pure logic only.

Formula (business-approved 2026-11-25): Demand = Local Generation + Received from Grid + Load Shed + Loss.
This file does NOT prove the PostgreSQL migration works; tests/integration/test_loss_migration.py does that against a real database.
"""

from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.features.data_entry import workflow as wf
from app.ml.dataset import DatasetConfig, build_series, evaluate_spec
from app.ml.target import MEASURE_COLUMNS, SpecError, validate_spec
from app.shared.operational_time import period_from_legacy

OFFICIAL = {
    "type": "LINEAR",
    "terms": [
        {"column": c, "coefficient": 1}
        for c in ("local_generation_mw", "received_from_grid_mw", "loadshed_mw", "loss_mw")
    ],
}
MIG = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0018_entry_loss_mw.py"
COLS = [
    "entry_id",
    "assignment_id",
    "feeder_id",
    "pbs_id",
    "entry_date",
    "entry_hour",
    *MEASURE_COLUMNS,
    "status",
    "recorded_at",
]


def row(i, recv, local, shed, loss, hour=0, status="APPROVED"):  # type: ignore[no-untyped-def]
    return [
        i,
        1,
        10,
        1,
        date(2026, 1, 1),
        hour,
        recv,
        local,
        shed,
        None,
        loss,
        status,
        datetime(2026, 1, 1),
    ]


def frame(rows):  # type: ignore[no-untyped-def]
    df = pd.DataFrame(rows, columns=COLS)
    df["period_start_at"] = [
        period_from_legacy(d, int(h)).start_at
        for d, h in zip(df["entry_date"], df["entry_hour"], strict=True)
    ]
    df["period_end_at"] = [t + timedelta(hours=1) for t in df["period_start_at"]]
    return df


def test_loss_is_a_measure_and_the_official_spec_is_valid() -> None:
    assert "loss_mw" in MEASURE_COLUMNS and len(MEASURE_COLUMNS) == 5
    assert len(validate_spec(OFFICIAL)["terms"]) == 4


def test_unknown_column_still_rejected() -> None:
    with pytest.raises(SpecError):
        validate_spec({"type": "COLUMN", "column": "loss"})


def test_official_formula_sums_all_four_components() -> None:
    v = evaluate_spec(frame([row(0, 100.0, 20.0, 5.0, 3.0)]), OFFICIAL)
    assert v.iloc[0] == 128.0


def test_zero_loss_equals_the_three_component_sum() -> None:
    v = evaluate_spec(frame([row(0, 100.0, 20.0, 5.0, 0.0)]), OFFICIAL)
    assert v.iloc[0] == 125.0


def test_missing_loss_is_not_treated_as_zero() -> None:
    v = evaluate_spec(frame([row(0, 100.0, 20.0, 5.0, None)]), OFFICIAL)
    assert np.isnan(v.iloc[0])


def test_missing_component_is_not_treated_as_zero_even_when_loss_is_present() -> None:
    for kw in ({"recv": None}, {"local": None}, {"shed": None}):
        a = dict(recv=100.0, local=20.0, shed=5.0, loss=1.0)
        a.update(kw)
        assert np.isnan(evaluate_spec(frame([row(0, **a)]), OFFICIAL).iloc[0])


def test_dataset_does_not_use_hours_with_unknown_loss() -> None:
    cov = pd.DataFrame(
        [(10, 1, date(2025, 12, 1), None)],
        columns=["feeder_id", "pbs_id", "effective_from", "effective_to"],
    )
    cfg = DatasetConfig(
        target_spec=OFFICIAL,
        feeder_aggregation="SUM",
        eligible_statuses=("APPROVED",),
        hour_convention="HOUR_BEGINNING",
    )
    e = frame([row(0, 100.0, 20.0, 5.0, 2.0, hour=0), row(1, 100.0, 20.0, 5.0, None, hour=1)])
    res = build_series(e, cov, cfg, date(2026, 1, 1), date(2026, 1, 1))
    f = res.frame.set_index("entry_hour")
    assert f.loc[0, "value"] == 127.0 and bool(f.loc[0, "value_usable"])
    assert not bool(f.loc[1, "value_usable"]) and np.isnan(f.loc[1, "value"])


def test_loss_alone_does_not_make_an_entry_submittable() -> None:
    assert "loss_mw" in wf.VALUE_FIELDS and "loss_mw" not in wf.MEASUREMENT_FIELDS
    assert wf.submit_problems({"loss_mw": 0}) != []
    assert wf.submit_problems({"loss_mw": 0, "received_from_grid_mw": 1}) == []


def test_migration_is_additive_and_never_rewrites_history() -> None:
    s = MIG.read_text()
    assert "ADD COLUMN loss_mw numeric(12,3)" in s and "SET DEFAULT 0" in s
    assert s.index("ADD COLUMN loss_mw") < s.index(
        "SET DEFAULT 0"
    )  # default set AFTER the add: old rows stay NULL
    for forbidden in (
        "UPDATE hourly_power_entries",
        "UPDATE hourly_power_entry_revisions",
        "DELETE FROM",
        "%",
    ):
        assert forbidden not in s.replace("UPDATE OF", ""), forbidden


def _literal(name: str) -> str:
    import ast

    for node in ast.parse(MIG.read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            return str(ast.literal_eval(node.value))
    raise AssertionError(name)


def test_migration_replaces_both_triggers_with_loss_aware_versions() -> None:
    for name in ("_REVISION_FN", "_GUARD_FN"):
        assert "NEW.loss_mw IS DISTINCT FROM OLD.loss_mw" in _literal(name)


def test_downgrade_functions_are_the_pre_loss_versions() -> None:
    pytest.importorskip("alembic")
    import importlib.util

    spec = importlib.util.spec_from_file_location("m0018", MIG)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for fn in (m._REVISION_FN_OLD, m._GUARD_FN_OLD):
        assert "loss_mw" not in fn
    assert m._GUARD_FN_OLD.count("OLD.demand_mw;") == 1
