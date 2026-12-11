import json
from itertools import pairwise

import numpy as np
import pandas as pd
import pytest

import app.ml.evaluation as ev
from app.ml import baselines
from app.ml.acceptance import AcceptanceCriteria, evaluate_acceptance, evaluate_acceptance_all
from app.ml.errors import InsufficientHistoryError, InvalidSeriesError, ModelUnavailable
from app.ml.evaluation import (
    EvalConfig,
    evaluate_dataset,
    evaluate_series,
    metrics,
    plan_folds,
)
from app.ml.features import build_features
from app.ml.models import fit_predict, make_model
from tests.unit.synth import make_series

DAY = pd.Timedelta(days=1)
FAST = EvalConfig(horizons=(1, 24), max_folds=4, min_train_rows=200)


def test_metrics_math_and_undefined_wape() -> None:
    m = metrics(np.array([10.0, 20.0]), np.array([12.0, 18.0]))
    assert (
        m["mae"] == 2.0
        and m["rmse"] == 2.0
        and abs(m["wape"] - 4 / 30) < 1e-12
        and m["bias"] == 0.0
    )
    over = metrics(np.array([10.0, 10.0]), np.array([12.0, 14.0]))
    assert over["bias"] == 3.0 and over["bias_pct"] == 30.0  # positive = over-forecast
    zero = metrics(np.array([0.0, 0.0]), np.array([1.0, 1.0]))
    assert (
        zero["wape"] is None and zero["bias_pct"] is None and zero["mae"] == 1.0
    )  # WAPE undefined, not infinite
    assert metrics(np.array([]), np.array([]))["n"] == 0


def test_fold_planning_is_chronological_and_conservative() -> None:
    cfg = EvalConfig(min_train_days=28, test_days=7, step_days=7, max_folds=3)
    first, last = (
        pd.Timestamp("2026-01-01", tz="Asia/Dhaka"),
        pd.Timestamp("2026-04-01", tz="Asia/Dhaka"),
    )
    folds = plan_folds(first, last, cfg)
    assert len(folds) == 3  # most recent windows only
    assert all(b.train_end - a.train_end == 7 * DAY for a, b in pairwise(folds))
    assert all(f.test_end - f.train_end == 7 * DAY and f.test_end <= last for f in folds)
    assert folds[-1].test_end > last - 7 * DAY
    with pytest.raises(InsufficientHistoryError):
        plan_folds(first, first + 34 * DAY, cfg)  # needs 28 + 7 days


def test_training_never_sees_beyond_cutoff_and_tests_start_after_it() -> None:
    seen: list[dict] = []
    original = ev.fit_predict

    def spy(name, train, test, random_state=42, n_jobs=2, columns=None):  # type: ignore[no-untyped-def]
        seen.append({"train": train, "test": test})
        return np.full(len(test), 1.0), 0

    ev.fit_predict = spy
    try:
        series = make_series(days=75, seed=7)
        evaluate_series(series, EvalConfig(horizons=(1, 24), max_folds=4, min_train_rows=100))
    finally:
        ev.fit_predict = original
    folds = plan_folds(series.index[0], series.index[-1], EvalConfig(horizons=(1, 24), max_folds=4))
    assert len(seen) == len(folds) == 4
    prev_train_size = 0
    for call, fold in zip(seen, folds, strict=True):
        tr, te = call["train"], call["test"]
        assert tr["target_ts"].max() <= fold.train_end  # no label beyond the cutoff
        assert te["origin_ts"].min() >= fold.train_end  # forecasts issued after cutoff
        assert te["target_ts"].max() <= fold.test_end and te["target_ts"].min() > fold.train_end
        assert tr["target_ts"].max() < te["target_ts"].min()  # train strictly precedes test
        assert tr["y"].notna().all() and te["y"].notna().all()
        assert len(tr) > prev_train_size  # expanding window
        prev_train_size = len(tr)


def test_baselines_are_pure_and_reproducible() -> None:
    s = make_series(days=20, seed=8)
    f = build_features(s, horizons=(1, 24)).dropna(subset=["y"])
    a, b = (
        baselines.predict_baseline(f, "seasonal_day"),
        baselines.predict_baseline(f, "seasonal_day"),
    )
    assert a.equals(b) and a.dropna().shape[0] > 0
    rows = f[f["seasonal_target_24"].notna()].head(50)
    for _, r in rows.iterrows():
        assert (
            baselines.predict_baseline(rows, "seasonal_day").loc[_]
            == s[r["target_ts"] - 24 * pd.Timedelta(hours=1)]
        )
    week = baselines.predict_baseline(f, "seasonal_week")
    assert week.isna().sum() > 0  # first week has no reference: NaN, not invented


def test_end_to_end_report_structure_determinism_and_honest_fields() -> None:
    s = make_series(days=75, seed=9)
    r1, r2 = evaluate_series(s, FAST), evaluate_series(s, FAST)
    assert json.dumps(r1, sort_keys=True, default=str) == json.dumps(
        r2, sort_keys=True, default=str
    )  # reproducible
    assert (
        r1["n_folds_used"] == 4
        and r1["test_rows"] > 0
        and r1["interval_coverage"] == r1["intervals"]["forward_evaluation"]["coverage"]
    )
    assert r1["prediction_coverage"] == 1.0 and r1["best_baseline"] in baselines.BASELINES
    assert [h["horizon"] for h in r1["by_horizon"]] == [1, 24]
    for key in ("mae", "rmse", "wape", "bias"):
        assert r1["candidate"][key] is not None and np.isfinite(r1["candidate"][key])
    assert set(r1["by_data_quality"]) == {"high_completeness", "degraded_completeness"}
    assert len(r1["per_fold"]) == 4 and any(
        "Only" in x and "days of history" in x for x in r1["limitations"]
    )
    assert any(x.startswith("Prediction intervals") for x in r1["limitations"])


def test_pipeline_sanity_candidate_exploits_recent_values_on_autocorrelated_synthetic_data() -> (
    None
):
    """Pipeline sanity ONLY: the synthetic series has AR(1) deviations, so a model that sees lags should beat a
    pure seasonal copy at horizon 1. This is NOT evidence about real-data accuracy."""
    r = evaluate_series(make_series(days=75, seed=11), FAST)
    h1 = r["by_horizon"][0]
    assert h1["horizon"] == 1
    assert h1["baselines"]["seasonal_day"]["relative_improvement_pct"] > 0


def test_insufficient_or_unusable_history_is_reported_not_hidden() -> None:
    with pytest.raises(InsufficientHistoryError):
        evaluate_series(make_series(days=20), FAST)
    empty = make_series(days=60)
    empty[:] = np.nan
    with pytest.raises(InsufficientHistoryError):
        evaluate_series(empty, FAST)
    sparse = make_series(days=60, seed=3, missing_frac=0.7)
    with pytest.raises(InsufficientHistoryError):
        evaluate_series(sparse, FAST)
    bad = make_series(days=60)
    bad.iloc[10] = -5.0
    with pytest.raises(InvalidSeriesError):
        evaluate_series(bad, FAST)


def test_missing_data_is_tolerated_and_degraded_conditions_are_reported() -> None:
    s = make_series(days=75, seed=12, missing_frac=0.08)
    r = evaluate_series(s, FAST)
    assert r["by_data_quality"]["degraded_completeness"]["n"] > 0
    assert r["data"]["usable_fraction"] < 1.0


def test_all_24_horizons_produce_rows_per_horizon() -> None:
    r = evaluate_series(make_series(days=60, seed=13), EvalConfig(max_folds=2, min_train_rows=500))
    assert [h["horizon"] for h in r["by_horizon"]] == list(range(1, 25))
    assert all(h["n"] > 0 for h in r["by_horizon"])


def test_dataset_level_evaluation_is_per_pbs_and_skips_short_series() -> None:
    long_s, short_s = make_series(days=70, seed=14), make_series(days=10, seed=15)
    frame = pd.concat(
        [
            pd.DataFrame({"pbs_id": 1, "ts": long_s.index, "value": long_s.to_numpy()}),
            pd.DataFrame({"pbs_id": 2, "ts": short_s.index, "value": short_s.to_numpy()}),
        ]
    )
    out = evaluate_dataset(frame, FAST, dataset_hash="abc")
    assert (
        out["dataset_hash"] == "abc" and "skipped" in out["pbs"][2] and "candidate" in out["pbs"][1]
    )


def test_model_factory_and_prediction_validation() -> None:
    with pytest.raises(ValueError):
        make_model("lstm")
    try:
        import xgboost  # noqa: F401

        have_xgb = True
    except ImportError:
        have_xgb = False
    if not have_xgb:
        with pytest.raises(ModelUnavailable):
            make_model("xgboost")
    f = build_features(make_series(days=40, seed=16), horizons=(1,)).dropna(subset=["y"])
    zero = f.copy()
    zero["y"] = 0.0
    pred, clipped = fit_predict("hist_gbr", zero.iloc[:600], zero.iloc[600:700])
    assert np.isfinite(pred).all() and (pred >= 0).all() and clipped >= 0


def test_acceptance_criteria_are_explicit_and_enforced() -> None:
    report = evaluate_series(make_series(days=75, seed=11), FAST)
    best = report["best_baseline"]
    observed = report["comparison"][best]["relative_improvement_pct"]
    lenient = AcceptanceCriteria(
        min_relative_wape_improvement_pct=-1000.0,
        max_abs_bias_pct=1000.0,
        min_folds=1,
        min_test_rows=1,
        required_horizons=(1, 24),
    )  # TEST ONLY values
    assert evaluate_acceptance(report, lenient)["passed"] is True
    strict_improvement = AcceptanceCriteria(
        min_relative_wape_improvement_pct=observed + 50,
        max_abs_bias_pct=1000.0,
        min_folds=1,
        min_test_rows=1,
        required_horizons=(1,),
    )
    res = evaluate_acceptance(report, strict_improvement)
    assert res["passed"] is False and any(not c["passed"] for c in res["checks"])
    too_many_folds = AcceptanceCriteria(
        -1000.0, 1000.0, min_folds=99, min_test_rows=1, required_horizons=()
    )
    assert evaluate_acceptance(report, too_many_folds)["passed"] is False
    assert evaluate_acceptance({"skipped": "no data"}, lenient)["passed"] is False
    assert (
        evaluate_acceptance_all({"pbs": {}}, lenient)["all_passed"] is False
    )  # empty never passes
    assert (
        evaluate_acceptance_all({"pbs": {1: report, 2: {"skipped": "x"}}}, lenient)["all_passed"]
        is False
    )
    assert evaluate_acceptance_all({"pbs": {1: report}}, lenient)["all_passed"] is True
    with pytest.raises(TypeError):
        AcceptanceCriteria()  # type: ignore[call-arg]                                      # no defaults: must be decided


def test_hours_before_the_first_observation_are_history_not_missing_data() -> None:
    """The requested window is usually longer than the history that exists (regression: a PBS with 70 good days
    was rejected as '19% usable' against the 365-day default window)."""
    s = make_series(days=70, seed=5)
    lead = pd.Series(
        np.nan,
        index=pd.date_range(end=s.index[0] - pd.Timedelta(hours=1), periods=24 * 300, freq="h"),
    )
    padded = pd.concat([lead, s])
    assert padded.notna().mean() < 0.2  # what the old check measured
    r = evaluate_series(padded, FAST)
    assert r["data"]["usable_fraction"] == 1.0
    assert r["data"]["span_days"] == pytest.approx(70, abs=1)  # history span, not window length
    trailing = pd.concat(
        [
            s,
            pd.Series(
                np.nan,
                index=pd.date_range(
                    start=s.index[-1] + pd.Timedelta(hours=1), periods=24 * 300, freq="h"
                ),
            ),
        ]
    )
    assert evaluate_series(trailing, FAST)["data"]["usable_fraction"] == 1.0


def test_gaps_inside_the_history_still_count_against_it() -> None:
    s = make_series(days=60, seed=3, missing_frac=0.7)
    lead = pd.Series(
        np.nan,
        index=pd.date_range(end=s.index[0] - pd.Timedelta(hours=1), periods=24 * 100, freq="h"),
    )
    with pytest.raises(InsufficientHistoryError):
        evaluate_series(pd.concat([lead, s]), FAST)
