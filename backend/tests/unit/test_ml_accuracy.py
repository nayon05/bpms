import numpy as np
import pandas as pd
import pytest

from app.ml.accuracy import score_forecasts
from app.ml.evaluation import EvalConfig, evaluate_series
from app.ml.summary import summarize_evaluation
from tests.unit.synth import make_series

H = pd.Timedelta(hours=1)
T0 = pd.Timestamp("2026-01-10 00:00", tz="Asia/Dhaka")


def fc(rows):  # type: ignore[no-untyped-def]
    return pd.DataFrame(
        rows,
        columns=[
            "model_version_id",
            "algorithm",
            "target_definition_id",
            "horizon_hours",
            "target_ts",
            "predicted_mw",
        ],
    )


def actual(values):  # type: ignore[no-untyped-def]
    return pd.Series(values, index=pd.date_range(T0, periods=len(values), freq="h"))


def test_scores_per_model_and_horizon_and_matches_by_target_time() -> None:
    f = fc(
        [
            (1, "hist_gbr", 5, 1, T0, 10.0),
            (1, "hist_gbr", 5, 1, T0 + H, 20.0),
            (1, "hist_gbr", 5, 24, T0 + 2 * H, 30.0),
            (2, "hist_gbr", 5, 1, T0, 11.0),
        ]
    )
    groups, pending = score_forecasts(f, actual([12.0, 18.0, 33.0]), T0 + 10 * H)
    assert pending == 0
    g = {(x["model_version_id"], x["horizon_hours"]): x for x in groups}
    h1 = g[(1, 1)]
    assert (
        h1["n_forecasts"] == 2 and h1["n_matched"] == 2 and h1["mae"] == 2.0 and h1["rmse"] == 2.0
    )
    assert h1["bias"] == 0.0 and abs(h1["wape"] - 4 / 30) < 1e-12
    assert (
        g[(1, 24)]["bias"] == -3.0 and g[(1, 24)]["small_sample"] is True
    )  # under-forecast; tiny sample flagged
    overall = g[(1, None)]
    assert overall["n_forecasts"] == 3 and abs(overall["mae"] - (2 + 2 + 3) / 3) < 1e-12
    assert g[(2, 1)]["mae"] == 1.0  # models are scored separately


def test_unfinished_intervals_are_pending_not_scored() -> None:
    f = fc([(1, "hist_gbr", 5, 1, T0, 10.0), (1, "hist_gbr", 5, 1, T0 + H, 20.0)])
    groups, pending = score_forecasts(
        f, actual([10.0, 20.0]), T0 + 1 * H + H // 2
    )  # hour T0+1 has not finished
    assert pending == 1 and groups[0]["n_forecasts"] == 1
    none_done, pending2 = score_forecasts(f, actual([10.0, 20.0]), T0)
    assert none_done == [] and pending2 == 2


def test_missing_actuals_reduce_matched_pct_but_do_not_distort_errors() -> None:
    f = fc(
        [
            (1, "hist_gbr", 5, 1, T0, 10.0),
            (1, "hist_gbr", 5, 1, T0 + H, 20.0),
            (1, "hist_gbr", 5, 1, T0 + 5 * H, 99.0),
        ]
    )
    series = actual([10.0, np.nan, 0.0, 0.0])  # T0+1 unusable; T0+5 has no actual at all
    groups, _ = score_forecasts(f, series, T0 + 20 * H)
    h1 = [x for x in groups if x["horizon_hours"] == 1][0]
    assert h1["n_forecasts"] == 3 and h1["n_matched"] == 1 and h1["matched_pct"] == 33.33
    assert h1["mae"] == 0.0  # only the matched pair counts


def test_no_matches_gives_null_metrics_not_zeros() -> None:
    f = fc([(1, "hist_gbr", 5, 1, T0, 10.0)])
    groups, _ = score_forecasts(
        f, pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="Asia/Dhaka")), T0 + 5 * H
    )
    row = groups[0]
    assert (
        row["n_matched"] == 0
        and row["mae"] is None
        and row["wape"] is None
        and row["matched_pct"] == 0.0
    )


def test_empty_input_and_timezone_independence() -> None:
    assert score_forecasts(fc([]), actual([1.0]), T0) == ([], 0)
    f = fc([(1, "hist_gbr", 5, 1, T0, 10.0)])
    utc_actuals = actual([12.0]).tz_convert("UTC")  # same instant, different tz
    groups, _ = score_forecasts(f, utc_actuals, T0 + 5 * H)
    assert groups[0]["n_matched"] == 1 and groups[0]["mae"] == 2.0
    dup = pd.Series([1.0, 2.0], index=pd.DatetimeIndex([T0, T0]))
    with pytest.raises(ValueError):
        score_forecasts(f, dup, T0 + 5 * H)


def test_evaluation_summary_extracts_headlines_and_tolerates_missing() -> None:
    report = evaluate_series(
        make_series(days=70, seed=11), EvalConfig(horizons=(1, 24), max_folds=3, min_train_rows=200)
    )
    s = summarize_evaluation(report)
    assert s["best_baseline"] in ("seasonal_day", "seasonal_week") and s["n_folds_used"] == 3
    assert s["horizon_1"]["horizon"] == 1 and s["horizon_24"]["n"] > 0 and s["limitations"]
    assert summarize_evaluation(None) is None and summarize_evaluation({}) is None
    partial = {
        "candidate": {"wape": 0.1},
        "comparison": {},
        "best_baseline": None,
        "by_horizon": [],
    }
    assert summarize_evaluation(partial)["horizon_1"] is None


# ---- live interval coverage: of the matched forecasts that CARRIED bounds, how many actuals fell inside --------------------


def fcb(rows):  # type: ignore[no-untyped-def]
    return pd.DataFrame(
        rows,
        columns=[
            "model_version_id",
            "algorithm",
            "target_definition_id",
            "horizon_hours",
            "target_ts",
            "predicted_mw",
            "lower_mw",
            "upper_mw",
        ],
    )


def overall(groups, model=1):  # type: ignore[no-untyped-def]
    return next(g for g in groups if g["model_version_id"] == model and g["horizon_hours"] is None)


def test_interval_coverage_counts_only_matched_bounded_forecasts_and_the_bounds_are_inclusive() -> (
    None
):
    nan = float("nan")
    act = actual([10.0, 20.0, 30.0, 40.0, 50.0, 60.0])
    f = fcb(
        [
            (1, "hist_gbr", 5, 1, T0, 10.0, 10.0, 12.0),  # actual 10 == lower: covered (inclusive)
            (
                1,
                "hist_gbr",
                5,
                1,
                T0 + H,
                20.0,
                18.0,
                20.0,
            ),  # actual 20 == upper: covered (inclusive)
            (1, "hist_gbr", 5, 1, T0 + 2 * H, 30.0, 31.0, 35.0),  # actual 30 < lower: NOT covered
            (1, "hist_gbr", 5, 1, T0 + 3 * H, 40.0, 35.0, 45.0),  # covered
            (
                1,
                "hist_gbr",
                5,
                1,
                T0 + 4 * H,
                50.0,
                nan,
                nan,
            ),  # no bounds: scored for error, never for coverage
            (
                1,
                "hist_gbr",
                5,
                1,
                T0 + 10 * H,
                99.0,
                90.0,
                100.0,
            ),  # bounds but NO actual (beyond the series): not matched, not counted
        ]
    )
    groups, pending = score_forecasts(f, act, T0 + 30 * H)
    g = overall(groups)
    assert pending == 0 and g["n_forecasts"] == 6 and g["n_matched"] == 5
    assert g["n_interval"] == 4 and g["interval_coverage"] == 0.75


def test_no_bounds_means_no_coverage_figure_not_zero_percent() -> None:
    groups, _ = score_forecasts(
        fc([(1, "hist_gbr", 5, 1, T0, 10.0), (1, "hist_gbr", 5, 1, T0 + H, 20.0)]),
        actual([10.0, 20.0]),
        T0 + 30 * H,
    )
    g = overall(groups)
    assert (
        g["n_interval"] == 0
        and g["interval_coverage"] is None
        and g["interval_small_sample"] is True
    )


def test_coverage_is_reported_per_horizon_and_per_model() -> None:
    act = actual([10.0, 20.0, 30.0, 40.0])
    f = fcb(
        [
            (1, "hist_gbr", 5, 1, T0, 10.0, 9.0, 11.0),
            (1, "hist_gbr", 5, 1, T0 + H, 20.0, 19.0, 21.0),  # h1: 2 of 2
            (1, "hist_gbr", 5, 24, T0 + 2 * H, 30.0, 40.0, 50.0),
            (1, "hist_gbr", 5, 24, T0 + 3 * H, 40.0, 41.0, 50.0),  # h24: 0 of 2
            (2, "hist_gbr", 5, 1, T0, 10.0, 1.0, 2.0),  # model 2: 0 of 1
        ]
    )
    groups, _ = score_forecasts(f, act, T0 + 30 * H)
    by = {(g["model_version_id"], g["horizon_hours"]): g for g in groups}
    assert by[(1, 1)]["interval_coverage"] == 1.0 and by[(1, 24)]["interval_coverage"] == 0.0
    assert by[(1, None)]["interval_coverage"] == 0.5 and by[(2, None)]["interval_coverage"] == 0.0


def test_forecasts_whose_target_hour_has_not_finished_are_neither_scored_nor_counted_for_coverage() -> (
    None
):
    f = fcb(
        [
            (1, "hist_gbr", 5, 1, T0, 10.0, 9.0, 11.0),
            (1, "hist_gbr", 5, 1, T0 + 5 * H, 10.0, 9.0, 11.0),
        ]
    )
    groups, pending = score_forecasts(
        f, actual([10.0] * 6), T0 + 2 * H
    )  # only the first target interval has completed
    assert pending == 1 and overall(groups)["n_interval"] == 1


def test_the_live_coverage_sample_flag_uses_the_same_small_sample_threshold() -> None:
    n = 30
    act = pd.Series([10.0] * n, index=pd.date_range(T0, periods=n, freq="h"))
    rows = [(1, "hist_gbr", 5, 1, T0 + i * H, 10.0, 9.0, 11.0) for i in range(n)]
    big, _ = score_forecasts(fcb(rows), act, T0 + 100 * H)
    small, _ = score_forecasts(fcb(rows[:29]), act, T0 + 100 * H)
    assert (
        overall(big)["interval_small_sample"] is False and overall(big)["interval_coverage"] == 1.0
    )
    assert overall(small)["interval_small_sample"] is True


def test_a_forecast_with_only_one_bound_is_not_an_interval_and_is_not_counted() -> None:
    nan = float("nan")
    f = fcb(
        [
            (1, "hist_gbr", 5, 1, T0, 10.0, 9.0, 11.0),  # complete and covered
            (1, "hist_gbr", 5, 1, T0 + H, 20.0, 19.0, nan),  # only a lower bound
            (1, "hist_gbr", 5, 1, T0 + 2 * H, 30.0, nan, 31.0),
        ]
    )  # only an upper bound
    g = overall(score_forecasts(f, actual([10.0, 20.0, 30.0]), T0 + 30 * H)[0])
    assert g["n_interval"] == 1 and g["interval_coverage"] == 1.0


def test_the_interval_sample_flag_depends_on_bounded_forecasts_not_on_all_matched_ones() -> None:
    n = 40
    act = pd.Series([10.0] * n, index=pd.date_range(T0, periods=n, freq="h"))
    rows = [
        (
            1,
            "hist_gbr",
            5,
            1,
            T0 + i * H,
            10.0,
            9.0 if i < 5 else float("nan"),
            11.0 if i < 5 else float("nan"),
        )
        for i in range(n)
    ]
    g = overall(score_forecasts(fcb(rows), act, T0 + 100 * H)[0])
    assert g["n_matched"] == 40 and g["small_sample"] is False  # plenty of matched forecasts ...
    assert (
        g["n_interval"] == 5 and g["interval_small_sample"] is True
    )  # ... but only five carried bounds
