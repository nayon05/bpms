"""Prediction intervals (app.ml.intervals): the maths, the forward-in-time evidence, the publication gate, and the real
evaluation end to end on synthetic data. Everything here is executed (numpy/pandas/scikit-learn); no database."""

import json
import math

import numpy as np
import pandas as pd
import pytest

from app.ml import intervals as iv
from app.ml.evaluation import EvalConfig, evaluate_series
from tests.unit.source_text import squash
from tests.unit.synth import make_series

PRED = 50.0


def frame(
    n_folds: int, per_horizon: int = 120, scale=1.0, horizons=(1, 24), seed: int = 0
) -> pd.DataFrame:  # type: ignore[no-untyped-def]
    """Out-of-fold rows: fold, horizon, y, pred_candidate. `scale` is a number or a list (one error scale per fold)."""
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(n_folds):
        s = scale[k] if isinstance(scale, (list, tuple)) else scale
        for h in horizons:
            for _ in range(per_horizon):
                rows.append((k, h, PRED + rng.normal(0, s), PRED))
    return pd.DataFrame(rows, columns=["fold", "horizon", "y", "pred_candidate"])


# --------------------------------------------------------------------------------------------------- the quantile


def test_conformal_quantile_uses_the_finite_sample_rank():
    scores = np.arange(1, 11, dtype=float)
    assert iv.conformal_quantile(scores, 0.2) == 9.0  # ceil(11 * 0.8) = 9th smallest
    assert (
        iv.conformal_quantile(scores, 0.05) is None
    )  # ceil(11 * 0.95) = 11 > 10: this level cannot be guaranteed
    assert iv.conformal_quantile(scores[::-1], 0.2) == 9.0  # order does not matter
    assert iv.conformal_quantile(np.array([]), 0.2) is None


def test_non_finite_scores_are_ignored_not_propagated():
    assert (
        iv.conformal_quantile(np.array([1, 2, 3, np.nan, np.inf, 4, 5, 6, 7, 8, 9, 10.0]), 0.2)
        == 9.0
    )


def test_wilson_interval_known_values_and_edges():
    lo, hi = iv.wilson_interval(80, 100)  # type: ignore[misc]
    assert 0.71 < lo < 0.72 and 0.86 < hi < 0.87
    assert iv.wilson_interval(0, 0) is None
    lo0, hi0 = iv.wilson_interval(0, 50)  # type: ignore[misc]
    assert lo0 == 0.0 and hi0 > 0
    assert iv.wilson_interval(50, 50)[1] == 1.0  # type: ignore[index]


def test_bounds_never_go_below_zero_and_are_rounded():
    assert iv.bounds(3.0, 5.0) == (0.0, 8.0)
    assert iv.bounds(10.123456, 1.0) == (9.123, 11.123)


def test_the_conformal_guarantee_holds_on_average_over_many_calibrations():
    # The guarantee is MARGINAL: averaged over independent calibration sets, coverage is at least the nominal level and
    # within ~1/(n+1) of it. A single calibration of 1,000 errors varies by about +-1.3 points (its own sampling error),
    # so one run proves nothing; 60 seeded calibrations give a mean with a standard error near 0.2 points.
    covs = []
    for seed in range(60):
        rng = np.random.default_rng(seed)
        q = iv.conformal_quantile(np.abs(rng.normal(0, 3, 1000)), 0.2)
        covs.append(float((np.abs(rng.normal(0, 3, 20000)) <= q).mean()))
    mean = float(np.mean(covs))
    assert abs(mean - 0.80) < 0.01, (
        mean
    )  # close to nominal (60 draws leave about +-0.4 points of noise)
    assert (
        min(covs) < 0.80 < max(covs)
    )  # individual calibrations do scatter around the nominal level


# ------------------------------------------------------------------------------------------ forward-in-time evidence


def test_calibration_has_one_half_width_per_horizon_and_counts_its_errors():
    cal = iv.calibrate(frame(3, per_horizon=100), alpha=0.2)
    assert (
        set(cal) == {1, 24} and cal[1]["n"] == cal[24]["n"] == 300 and cal[1]["half_width_mw"] > 0
    )


def test_each_fold_is_scored_only_with_widths_from_strictly_earlier_folds():
    # fold 0: tiny errors; fold 1: huge errors. If fold 1 were allowed to calibrate itself, coverage would be ~80%.
    f = frame(2, per_horizon=150, scale=[0.1, 100.0])
    fwd = iv.forward_coverage(f, 0.2)
    assert (
        fwd["n_test_folds"] == 1 and fwd["coverage"] < 0.05
    )  # widths came from fold 0 alone: they miss almost everything
    assert [x["fold"] for x in fwd["by_fold"]] == [1]


def test_the_first_fold_is_never_a_test_fold():
    fwd = iv.forward_coverage(frame(1), 0.2)
    assert fwd["n_test_folds"] == 0 and fwd["coverage"] is None and fwd["by_horizon"] == []


def test_forward_coverage_matches_the_nominal_level_on_stationary_noise():
    fwd = iv.forward_coverage(frame(8, per_horizon=300, scale=2.0, seed=3), 0.2)
    assert fwd["n_test_folds"] == 7 and abs(fwd["coverage"] - 0.80) < 0.03
    lo, hi = fwd["coverage_ci95"]
    assert lo < fwd["coverage"] < hi and fwd["mean_width_mw"] > 0


def test_a_level_the_data_cannot_support_yields_no_half_width_and_no_claim():
    tiny = frame(2, per_horizon=5)  # 5 errors: rank ceil(6 * 0.99) = 6 > 5
    assert iv.calibrate(tiny, alpha=0.01)[1]["half_width_mw"] is None
    assert iv.forward_coverage(tiny, 0.01)["coverage"] is None


# --------------------------------------------------------------------------------------------- the publication gate


def report(f: pd.DataFrame, horizons=(1, 24)) -> dict:  # type: ignore[type-arg]
    return iv.interval_report(f, horizons)


def test_good_evidence_passes_the_gate_and_everything_is_json_serialisable():
    r = report(frame(8, per_horizon=300, scale=2.0, seed=3))
    assert (
        r["publishable"] is True
        and r["reasons"] == []
        and r["method"] == iv.METHOD
        and r["nominal"] == 0.8
    )
    assert set(r["calibration"]) == {"1", "24"} and r["rule"]["min_test_folds"] == iv.MIN_TEST_FOLDS
    json.dumps(r)


@pytest.mark.parametrize(
    "builder, needle",
    [
        (lambda: frame(3, per_horizon=300), "later fold"),  # only 2 test folds
        (lambda: frame(8, per_horizon=5), "held-out points"),  # too few points
        (
            lambda: frame(8, per_horizon=300, scale=[1.0] * 4 + [50.0] * 4),
            "below",
        ),  # under-covers once errors grow
    ],
)
def test_each_failing_condition_blocks_publication_with_a_reason(builder, needle):
    r = report(builder())
    assert r["publishable"] is False and any(needle in x for x in r["reasons"]), r["reasons"]


def test_each_clause_of_the_gate_fires_on_its_own():
    # Evidence built so that exactly ONE condition fails; otherwise another failing condition would mask a broken clause.
    # (a) enough per-horizon points (7 test folds x 8 = 56 >= 50) but fewer than 200 overall
    only_total = report(frame(8, per_horizon=8, scale=2.0, seed=11))
    assert any("(need 200)" in r for r in only_total["reasons"]) and not any(
        r.startswith("horizon 1: fewer than 50") for r in only_total["reasons"]
    )
    # (b) the product horizons are fine but a third horizon (6 h) collapses, dragging OVERALL coverage below the floor
    good = frame(8, per_horizon=300, scale=2.0, horizons=(1, 24), seed=3)
    bad = frame(8, per_horizon=600, scale=[1.0] * 3 + [60.0] * 5, horizons=(6,), seed=9)
    overall_only = report(pd.concat([good, bad], ignore_index=True), horizons=(1, 6, 24))
    assert overall_only["publishable"] is False
    assert any(r.startswith("measured coverage") for r in overall_only["reasons"])
    assert not any(
        r.startswith("horizon 1:") or r.startswith("horizon 24:") for r in overall_only["reasons"]
    )
    # (c) overall coverage is fine (dominated by 1 h) but 24 h under-covers
    big = frame(8, per_horizon=2000, scale=2.0, horizons=(1,), seed=4)
    weak = frame(8, per_horizon=120, scale=[1.0] * 3 + [60.0] * 5, horizons=(24,), seed=5)
    h24_only = report(pd.concat([big, weak], ignore_index=True))
    assert h24_only["forward_evaluation"]["coverage"] >= 0.75
    assert (
        any(r.startswith("horizon 24: measured coverage") for r in h24_only["reasons"])
        and h24_only["publishable"] is False
    )
    # (d) plenty of points overall, but the 24 h horizon has only 7 test folds x 6 = 42 held-out points (< 50)
    few24 = frame(8, per_horizon=6, scale=2.0, horizons=(24,), seed=6)
    thin = report(
        pd.concat(
            [frame(8, per_horizon=2000, scale=2.0, horizons=(1,), seed=4), few24], ignore_index=True
        )
    )
    assert (
        any(r == "horizon 24: fewer than 50 held-out points" for r in thin["reasons"])
        and thin["publishable"] is False
    )


def test_a_missing_product_horizon_blocks_publication():
    r = report(frame(8, per_horizon=300, horizons=(2, 5)), horizons=(2, 5))
    assert r["publishable"] is False and any("product horizons" in x for x in r["reasons"])
    r2 = report(
        frame(8, per_horizon=300, horizons=(1,)), horizons=(1, 24)
    )  # 24 h required but absent from the data
    assert r2["publishable"] is False and any("horizon 24" in x for x in r2["reasons"])


def test_too_few_calibration_errors_for_a_product_horizon_blocks_publication():
    r = report(frame(8, per_horizon=12, scale=2.0))  # 96 errors per horizon < 100
    assert r["publishable"] is False and any("calibration errors" in x for x in r["reasons"])


def test_over_coverage_is_reported_but_does_not_block():
    f = frame(
        8, per_horizon=300, scale=[10.0] * 2 + [0.5] * 6, seed=5
    )  # calibrated wide, then errors shrink
    r = report(f)
    assert r["forward_evaluation"]["coverage"] > 0.90 and r["publishable"] is True
    assert any("conservative" in n for n in r["notes"])


def test_rows_with_missing_or_infinite_values_are_dropped_before_anything_is_computed():
    clean = frame(8, per_horizon=300, scale=2.0, seed=3)
    dirty = clean.copy()
    dirty.loc[dirty.index[::17], "y"] = np.nan
    dirty.loc[dirty.index[5::23], "pred_candidate"] = np.inf
    dropped = dirty[np.isfinite(dirty["y"]) & np.isfinite(dirty["pred_candidate"])]
    assert len(dropped) < len(clean)
    assert report(dirty) == report(dropped)  # same evidence as if those rows never existed
    assert (
        report(dirty)["forward_evaluation"]["coverage"] > 0.70
    )  # not dragged down by unscorable rows


def test_a_nominal_level_outside_the_supported_range_is_refused():
    for bad in (0.49, 1.0, 1.5):
        with pytest.raises(ValueError, match="nominal"):
            iv.interval_report(frame(2), (1, 24), nominal=bad)


# ---------------------------------------------------------------------------------------- applying an interval


def published() -> dict:  # type: ignore[type-arg]
    return report(frame(8, per_horizon=300, scale=2.0, seed=3))


def test_only_a_passing_report_produces_bounds_and_they_are_clipped_and_leveled():
    r = published()
    lo, hi, level = iv.interval_for(r, 1, 50.0)  # type: ignore[misc]
    half = r["calibration"]["1"]["half_width_mw"]
    assert (
        level == 0.8
        and math.isclose(hi - 50.0, half, abs_tol=1e-3)
        and math.isclose(50.0 - lo, half, abs_tol=1e-3)
    )
    assert iv.interval_for(r, 1, 0.5)[0] == 0.0  # type: ignore[index]  (clipped at zero)
    failing = report(frame(3, per_horizon=300))
    assert failing["publishable"] is False and iv.interval_for(failing, 1, 50.0) is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.update(method="something_else"),
        lambda r: r.update(publishable=False),
        lambda r: r.update(publishable="yes"),
        lambda r: r["calibration"].pop("1"),
        lambda r: r["calibration"]["1"].update(half_width_mw=None),
        lambda r: r["calibration"]["1"].update(half_width_mw=float("nan")),
        lambda r: r["calibration"]["1"].update(half_width_mw=-1.0),
        lambda r: r.update(nominal=1.2),
        lambda r: r.update(nominal="0.8"),
    ],
)
def test_a_damaged_or_foreign_report_never_yields_bounds(mutate):
    r = published()
    mutate(r)
    assert iv.interval_for(r, 1, 50.0) is None


def test_no_report_and_non_finite_predictions_yield_no_bounds():
    assert iv.interval_for(None, 1, 50.0) is None and iv.interval_for({}, 1, 50.0) is None
    assert iv.interval_for(published(), 1, float("nan")) is None
    assert iv.interval_for(published(), 7, 50.0) is None  # a horizon that was never calibrated


# --------------------------------------------------------- the real evaluation, end to end (synthetic data only)


def test_the_real_evaluation_reports_measured_coverage_and_publishes_only_with_enough_folds():
    long = evaluate_series(
        make_series(days=120, seed=1), EvalConfig(horizons=(1, 24), max_folds=8, min_train_rows=200)
    )
    f = long["intervals"]["forward_evaluation"]
    assert long["interval_coverage"] == f["coverage"] and f["n_test_folds"] >= iv.MIN_TEST_FOLDS
    assert (
        abs(f["coverage"] - 0.80) < 0.08
    )  # mechanics check on synthetic noise, not a claim about real data
    assert long["intervals"]["publishable"] is True
    assert any(x.startswith("Prediction intervals (80%") for x in long["limitations"])
    short = evaluate_series(
        make_series(days=60, seed=21), EvalConfig(horizons=(1, 24), max_folds=2, min_train_rows=200)
    )
    assert short["intervals"]["publishable"] is False
    assert any(x.startswith("Prediction intervals are not published") for x in short["limitations"])
    json.dumps(long, default=str)


# ------------------------------------------------------------------------ what goes into a forecast row (bounds_for_insert)


def test_bounds_are_written_only_when_intervals_are_on_and_the_models_own_evaluation_passed():
    good = published()
    on = iv.bounds_for_insert(True, good, 1, 50.0)
    assert on["lv"] == 0.8 and on["lo"] < 50.0 < on["up"]
    off = iv.bounds_for_insert(False, good, 1, 50.0)
    assert off == {
        "lo": None,
        "up": None,
        "lv": None,
    }  # switched off: never, however good the evaluation
    failing = report(frame(3, per_horizon=300))
    assert iv.bounds_for_insert(True, failing, 1, 50.0) == {"lo": None, "up": None, "lv": None}
    assert iv.bounds_for_insert(True, None, 1, 50.0) == {"lo": None, "up": None, "lv": None}
    assert iv.bounds_for_insert(True, good, 7, 50.0) == {
        "lo": None,
        "up": None,
        "lv": None,
    }  # horizon never calibrated


def test_stored_bounds_always_satisfy_the_database_constraint():
    # ck_forecast_interval_valid: 0 <= lower <= predicted <= upper, level in [0.5, 1). Checked over many rounded predictions.
    r = published()
    rng = np.random.default_rng(2)
    for p in list(rng.uniform(0, 400, 500)) + [0.0, 0.0004, 0.0005, 1e-9, 123456.789]:
        stored = round(float(p), 3)
        b = iv.bounds_for_insert(True, r, 24, stored)
        assert b["lo"] is not None and 0 <= b["lo"] <= stored <= b["up"] and 0.5 <= b["lv"] < 1, (
            stored,
            b,
        )


# ------------------------------------------------------------------------------------------------ static wiring

from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def test_migration_16_relaxes_the_constraint_safely_and_downgrades_cleanly():
    m = (ROOT / "migrations/versions/0016_prediction_intervals.py").read_text()
    assert (
        'revision = "0016"' in m
        and 'down_revision = "0015"' in m
        and "%" not in m.split("branch_labels", 1)[1]
    )
    up, down = m[m.index("def upgrade") : m.index("def downgrade")], m[m.index("def downgrade") :]
    for clause in (
        "lower_mw IS NULL AND upper_mw IS NULL AND interval_level IS NULL",
        "lower_mw >= 0",
        "lower_mw <= predicted_mw",
        "predicted_mw <= upper_mw",
        "interval_level >= 0.5",
        "interval_level < 1",
        "interval_level IS NOT NULL",
    ):
        assert clause in up, clause
    assert (
        "DROP CONSTRAINT ck_forecast_no_intervals" in up
        and "ADD COLUMN interval_level numeric(4, 3)" in up
    )
    # the old constraint can only come back after every stored interval has been cleared
    assert (
        down.index("SET lower_mw = NULL")
        < down.index("DROP COLUMN interval_level")
        < down.index("ADD CONSTRAINT ck_forecast_no_intervals")
    )
    # PostgreSQL drops a column's constraints together with the column, so DROP CONSTRAINT must come FIRST or it fails ("does not exist")
    assert down.index("DROP CONSTRAINT ck_forecast_interval_valid") < down.index(
        "DROP COLUMN interval_level"
    )


def test_intervals_are_off_by_default_and_the_job_uses_the_guarded_path():
    cfg = (ROOT / "app/config.py").read_text()
    assert "forecast_intervals_enabled: bool = False" in cfg
    tasks = (ROOT / "app/ml/tasks.py").read_text()
    body = tasks[
        tasks.index("_INSERT_COLUMNS = ") : tasks.index("HANDLERS")
    ]  # the INSERT constants (GF: one per subject) and run_forecast_job
    assert squash("bounds_for_insert(settings.forecast_intervals_enabled") in squash(body)
    assert squash('(mv.evaluation or {}).get("intervals")') in squash(body)
    cols = body.split("INSERT INTO power_forecasts (", 1)[1].split(")", 1)[0]
    values = body.split("VALUES (", 1)[1].split(")", 1)[0]
    assert len([c for c in cols.replace("\n", " ").split(",") if c.strip()]) == len(
        values.split(",")
    )  # columns and parameters line up
    assert all(x in cols for x in ("lower_mw", "upper_mw", "interval_level"))
    assert (
        "ON CONFLICT (pbs_id, model_version_id, forecast_origin, horizon_hours) DO NOTHING" in body
    )  # reruns stay idempotent
    assert (
        "ON CONFLICT (feeder_id, model_version_id, forecast_origin, horizon_hours) WHERE feeder_id IS NOT NULL"
        in body
    )  # GF: feeder forecasts too (partial unique index of 0040)


def test_the_error_message_mapping_follows_the_new_constraint_name():
    errs = (ROOT / "app/core/db_errors.py").read_text()
    assert '"ck_forecast_interval_valid"' in errs and "ck_forecast_no_intervals" not in errs


def test_the_pbs_forecast_never_presents_summed_feeder_intervals():
    # GF-15: a PBS forecast is a sum of feeder forecasts; feeder intervals cannot be added into a valid interval, so the PBS
    # view sends no bounds, says intervals are unavailable, and its notes explain why.
    from app.features.forecasting import aggregation_service, forecast_service
    from app.features.forecasting.api_schemas import ForecastPoint

    src = (ROOT / "app/features/forecasting/forecast_service.py").read_text()
    assert "intervals_available=False" in src and "interval_level=None" in src
    assert "lower_mw=" not in src and "upper_mw=" not in src
    assert ForecastPoint.model_fields["lower_mw"].default is None
    assert ForecastPoint.model_fields["upper_mw"].default is None
    assert aggregation_service.INTERVAL_NOTE in forecast_service.NOTES
    assert aggregation_service.INTERVAL_NOTE in aggregation_service.COMMON_NOTES
    agg_src = (ROOT / "app/features/forecasting/aggregation_schemas.py").read_text()
    assert "lower_mw" not in agg_src and "upper_mw" not in agg_src


def test_the_intervals_setting_is_documented_in_the_example_env_and_the_guides():
    docs = (ROOT.parent / "docs/deployment.md").read_text()
    env = (ROOT.parent / ".env.example").read_text()
    ml = (ROOT.parent / "docs/ml-pipeline.md").read_text()
    assert (
        "FORECAST_INTERVALS_ENABLED=false" in env
        and "FORECAST_INTERVALS_ENABLED" in docs
        and "## Prediction intervals" in ml
    )
    assert (
        f"at least **{iv.MIN_TEST_FOLDS} later folds**" in ml
    )  # the doc quotes the real gate, not a stale one
    assert (
        f"{iv.MIN_TEST_POINTS_OVERALL} held-out points" in ml
        and f"{iv.MIN_CALIBRATION_PER_HORIZON} calibration errors" in ml
    )
