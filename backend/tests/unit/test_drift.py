"""Model drift assessment (app.ml.drift): live behaviour versus the model's own training-time evaluation. Pure; executed here."""

import json
import math

import pytest

from app.ml.drift import INFO, WARNING, DriftPolicy, assess_groups, assess_model

P = DriftPolicy()  # min_matched 168, margin 25%, 3 folds, bias 5 points, coverage tol 10 points


def evaluation(folds=(0.040, 0.035, 0.050, 0.045), bias=-0.4, nominal=0.8):  # type: ignore[no-untyped-def]
    return {
        "per_fold": [
            {"fold": i, "candidate_wape": w, "best_baseline_wape": 0.06}
            for i, w in enumerate(folds)
        ],
        "candidate": {"wape": 0.042, "bias_pct": bias},
        "intervals": {"nominal": nominal, "publishable": True},
    }


def live(**kw):  # type: ignore[no-untyped-def]
    base = {
        "model_version_id": 7,
        "horizon_hours": None,
        "n_matched": 500,
        "wape": 0.045,
        "bias_pct": -0.4,
        "n_interval": 0,
        "interval_coverage": None,
    }
    base.update(kw)
    return base


def codes(findings):  # type: ignore[no-untyped-def]
    return [f["code"] for f in findings]


# ----------------------------------------------------------------------------------------------------- nothing unusual


def test_a_week_inside_the_training_range_raises_nothing():
    assert assess_model(7, evaluation(), live()) == []
    assert assess_model(7, evaluation(), live(wape=0.050)) == []  # equal to the worst training week
    assert (
        assess_model(7, evaluation(), live(wape=0.020)) == []
    )  # better than training is not drift


# ---------------------------------------------------------------------------------------------------------- error


def test_error_is_flagged_only_above_the_worst_training_week_plus_the_margin_and_the_boundary_is_strict():
    worst, limit = 0.050, 0.050 * 1.25  # 0.0625
    assert assess_model(7, evaluation(), live(wape=limit)) == []
    (f,) = assess_model(7, evaluation(), live(wape=limit + 0.0001))
    assert (
        f["code"] == "WAPE_ABOVE_TRAINING_RANGE"
        and f["severity"] == WARNING
        and f["model_version_id"] == 7
    )
    assert (
        f["observed"] == pytest.approx(limit + 0.0001) and f["expected"] == worst and f["n"] == 500
    )
    assert (
        "worst training week (5.0%" in f["message"] and "typical week 4.2%" in f["message"]
    )  # median of 3.5, 4.0, 4.5, 5.0 = 4.25


def test_the_typical_week_in_the_message_is_a_true_median_for_odd_and_even_counts():
    odd = assess_model(7, evaluation(folds=(0.02, 0.03, 0.10)), live(wape=0.9))
    even = assess_model(7, evaluation(folds=(0.02, 0.04, 0.06, 0.10)), live(wape=0.9))
    assert "typical week 3.0%" in odd[0]["message"] and "typical week 5.0%" in even[0]["message"]


def test_the_margin_is_configurable_and_zero_means_anything_above_the_worst_week():
    strict = DriftPolicy(wape_margin=0.0)
    assert codes(assess_model(7, evaluation(), live(wape=0.0501), strict)) == [
        "WAPE_ABOVE_TRAINING_RANGE"
    ]
    assert assess_model(7, evaluation(), live(wape=0.0501), DriftPolicy(wape_margin=1.0)) == []


def test_without_enough_training_weeks_there_is_no_range_and_so_no_error_finding():
    f = assess_model(7, evaluation(folds=(0.04, 0.05)), live(wape=0.9))
    assert codes(f) == ["NO_TRAINING_RANGE"] and f[0]["severity"] == INFO and f[0]["n"] == 2
    assert codes(
        assess_model(
            7, evaluation(folds=(0.04, 0.05)), live(wape=0.9), DriftPolicy(min_training_folds=2)
        )
    ) == ["WAPE_ABOVE_TRAINING_RANGE"]


def test_undefined_values_are_skipped_not_guessed():
    e = evaluation(
        folds=(0.04, float("nan"), None, "x", True, 0.05, 0.03)
    )  # only 0.04, 0.05, 0.03 are usable
    assert assess_model(7, e, live(wape=None)) == []  # live WAPE undefined (all-zero actuals)
    assert assess_model(7, e, live(wape=float("nan"))) == []
    assert assess_model(7, e, live(wape=float("inf"))) == []
    assert codes(assess_model(7, e, live(wape=0.9))) == ["WAPE_ABOVE_TRAINING_RANGE"]


# ----------------------------------------------------------------------------------------------------------- bias


def test_bias_is_flagged_by_the_size_of_the_shift_in_either_direction_and_the_boundary_is_strict():
    assert assess_model(7, evaluation(bias=-0.4), live(bias_pct=4.6)) == []  # shift exactly 5.0
    (up,) = assess_model(7, evaluation(bias=-0.4), live(bias_pct=4.7))
    assert (
        up["code"] == "BIAS_SHIFT"
        and up["severity"] == WARNING
        and up["observed"] == 4.7
        and up["expected"] == -0.4
    )
    assert "+4.7%" in up["message"] and "-0.4%" in up["message"] and "5.1 points" in up["message"]
    assert codes(assess_model(7, evaluation(bias=-0.4), live(bias_pct=-5.5))) == ["BIAS_SHIFT"]


def test_bias_is_skipped_when_either_side_is_unknown():
    assert assess_model(7, evaluation(bias=None), live(bias_pct=50.0)) == []
    assert assess_model(7, evaluation(), live(bias_pct=None)) == []
    e = evaluation()
    e["candidate"] = "broken"
    assert assess_model(7, e, live(bias_pct=50.0)) == []


# ------------------------------------------------------------------------------------------------------- coverage


def test_live_interval_coverage_is_flagged_below_nominal_minus_tolerance_with_enough_bounded_forecasts():
    assert (
        assess_model(7, evaluation(), live(n_interval=300, interval_coverage=0.70)) == []
    )  # exactly nominal - tolerance
    (f,) = assess_model(7, evaluation(), live(n_interval=300, interval_coverage=0.699))
    assert (
        f["code"] == "INTERVAL_COVERAGE_LOW"
        and f["severity"] == WARNING
        and f["n"] == 300
        and f["expected"] == 0.8
    )
    assert (
        assess_model(7, evaluation(), live(n_interval=99, interval_coverage=0.1)) == []
    )  # too few bounded forecasts
    assert codes(assess_model(7, evaluation(), live(n_interval=100, interval_coverage=0.1))) == [
        "INTERVAL_COVERAGE_LOW"
    ]


def test_coverage_needs_a_valid_nominal_level_and_a_live_figure():
    assert (
        assess_model(7, evaluation(nominal=None), live(n_interval=300, interval_coverage=0.1)) == []
    )
    assert (
        assess_model(7, evaluation(nominal=1.2), live(n_interval=300, interval_coverage=0.1)) == []
    )
    assert assess_model(7, evaluation(), live(n_interval=300, interval_coverage=None)) == []
    e = evaluation()
    del e["intervals"]
    assert assess_model(7, e, live(n_interval=300, interval_coverage=0.1)) == []


# -------------------------------------------------------------------------------------------- honesty about thin data


def test_too_little_live_data_is_a_note_never_a_finding_and_the_threshold_is_exact():
    (f,) = assess_model(7, evaluation(), live(n_matched=167, wape=0.9, bias_pct=50.0))
    assert (
        f["code"] == "INSUFFICIENT_LIVE_DATA"
        and f["severity"] == INFO
        and f["observed"] == 167.0
        and f["expected"] == 168.0
    )
    assert "167" in f["message"] and "168" in f["message"]
    assert codes(assess_model(7, evaluation(), live(n_matched=168, wape=0.9))) == [
        "WAPE_ABOVE_TRAINING_RANGE"
    ]


def test_no_live_group_at_all_counts_as_no_live_data():
    assert codes(assess_model(7, evaluation(), None)) == ["INSUFFICIENT_LIVE_DATA"]
    assert codes(assess_model(7, evaluation(), live(n_matched=None))) == ["INSUFFICIENT_LIVE_DATA"]


@pytest.mark.parametrize("ev", [None, {}, "nope", [], 5])
def test_a_model_without_a_usable_stored_evaluation_cannot_be_compared(ev):
    (f,) = assess_model(7, ev, live(wape=0.9, bias_pct=99.0))
    assert f["code"] == "NO_TRAINING_BASELINE" and f["severity"] == INFO


def test_several_problems_are_all_reported_together():
    f = assess_model(
        7, evaluation(), live(wape=0.2, bias_pct=12.0, n_interval=400, interval_coverage=0.5)
    )
    assert codes(f) == ["WAPE_ABOVE_TRAINING_RANGE", "BIAS_SHIFT", "INTERVAL_COVERAGE_LOW"] and all(
        x["severity"] == WARNING for x in f
    )
    json.dumps(f)  # plain, serialisable data


# ----------------------------------------------------------------------------------------------------------- grouping


def test_each_model_is_assessed_once_using_its_all_horizon_group():
    groups = [
        {
            **live(model_version_id=2, horizon_hours=1, wape=0.9)
        },  # a per-horizon group is never the basis
        {**live(model_version_id=2, horizon_hours=None, wape=0.045)},
        {**live(model_version_id=1, horizon_hours=None, wape=0.20)},
        {**live(model_version_id=3, horizon_hours=24)},  # model 3 has no all-horizon group
    ]
    f = assess_groups(groups, {1: evaluation(), 2: evaluation(), 3: evaluation()})
    assert [(x["model_version_id"], x["code"]) for x in f] == [
        (1, "WAPE_ABOVE_TRAINING_RANGE"),
        (3, "INSUFFICIENT_LIVE_DATA"),
    ]


def test_a_model_with_no_stored_evaluation_is_reported_as_such_alongside_the_others():
    groups = [live(model_version_id=5), live(model_version_id=4, wape=0.3)]
    f = assess_groups(groups, {4: evaluation()})  # model 5 is missing from the evaluations
    assert [(x["model_version_id"], x["code"]) for x in f] == [
        (4, "WAPE_ABOVE_TRAINING_RANGE"),
        (5, "NO_TRAINING_BASELINE"),
    ]
    assert assess_groups([], {}) == []


# ----------------------------------------------------------------------------------------------------------- policy


def test_the_policy_is_validated():
    assert P.problems() == []
    for bad, needle in [
        (DriftPolicy(min_matched=10), "min_matched"),
        (DriftPolicy(wape_margin=-0.1), "wape_margin"),
        (DriftPolicy(wape_margin=6), "wape_margin"),
        (DriftPolicy(min_training_folds=1), "min_training_folds"),
        (DriftPolicy(bias_shift_points=0), "bias_shift_points"),
        (DriftPolicy(coverage_tolerance=0.6), "coverage_tolerance"),
        (DriftPolicy(min_interval_points=5), "min_interval_points"),
    ]:
        assert any(needle in p for p in bad.problems()), needle


def test_the_reference_range_comes_from_the_real_evaluation_not_from_constants():
    from app.ml.evaluation import EvalConfig, evaluate_series
    from tests.unit.synth import make_series

    ev = evaluate_series(
        make_series(days=90, seed=4), EvalConfig(horizons=(1, 24), max_folds=5, min_train_rows=200)
    )
    worst = max(f["candidate_wape"] for f in ev["per_fold"])
    assert assess_model(7, ev, live(wape=worst, bias_pct=ev["candidate"]["bias_pct"])) == []
    assert codes(
        assess_model(7, ev, live(wape=worst * 1.3, bias_pct=ev["candidate"]["bias_pct"]))
    ) == ["WAPE_ABOVE_TRAINING_RANGE"]
    assert math.isfinite(ev["candidate"]["bias_pct"])


def test_boundaries_are_immune_to_floating_point_noise():
    # 0.8 - 0.1 == 0.7000000000000001, 0.05 * 1.25 == 0.0625 only approximately, 4.6 - (-0.4) is not exactly 5.0 in binary.
    assert (
        assess_model(7, evaluation(nominal=0.8), live(n_interval=300, interval_coverage=0.70)) == []
    )
    assert (
        assess_model(7, evaluation(nominal=0.9), live(n_interval=300, interval_coverage=0.80)) == []
    )
    assert assess_model(7, evaluation(folds=(0.1, 0.2, 0.3)), live(wape=0.3 * 1.25)) == []
    assert assess_model(7, evaluation(bias=0.1), live(bias_pct=5.1)) == []
    assert assess_model(7, evaluation(bias=-0.3), live(bias_pct=4.7)) == []
    assert codes(
        assess_model(7, evaluation(nominal=0.8), live(n_interval=300, interval_coverage=0.6999))
    ) == ["INTERVAL_COVERAGE_LOW"]


# ------------------------------------------------------------------------------------------------ settings and service

import re  # noqa: E402
from dataclasses import fields  # noqa: E402
from pathlib import Path  # noqa: E402

from tests.unit.source_text import squash  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CFG = squash((ROOT / "app/config.py").read_text())


def setting(name: str) -> tuple[float, float | None, float | None]:
    """(default, lower bound, upper bound) of a drift_* Field in Settings, parsed from the source."""
    m = re.search(
        rf"drift_{name}:\w+=Field\(default=([\d.]+)(?:,(?:ge|gt)=([\d.]+))?(?:,le=([\d.]+))?\)", CFG
    )
    assert m, name
    return (
        float(m.group(1)),
        (float(m.group(2)) if m.group(2) else None),
        (float(m.group(3)) if m.group(3) else None),
    )


def test_every_setting_default_equals_the_policy_default_so_the_two_cannot_drift_apart():
    for f in fields(DriftPolicy):
        default, _, _ = setting(f.name)
        assert default == getattr(P, f.name), f.name
    assert {f.name for f in fields(DriftPolicy)} == {
        "min_matched",
        "wape_margin",
        "min_training_folds",
        "bias_shift_points",
        "coverage_tolerance",
        "min_interval_points",
    }


def test_the_allowed_setting_ranges_never_admit_a_policy_the_module_itself_would_reject():
    lows = {
        n: setting(n)[1]
        for n in (
            "min_matched",
            "wape_margin",
            "min_training_folds",
            "bias_shift_points",
            "coverage_tolerance",
            "min_interval_points",
        )
    }
    highs = {n: setting(n)[2] for n in lows}
    lows["bias_shift_points"] = (
        0.001  # declared with gt=0 (exclusive): the smallest legal value is just above it
    )
    for bound in (lows, highs):
        kwargs = {
            n: (int(v) if n in ("min_matched", "min_training_folds", "min_interval_points") else v)
            for n, v in bound.items()
            if v is not None
        }
        if len(kwargs) == len(lows):
            assert DriftPolicy(**kwargs).problems() == [], kwargs
    # bias_shift_points is declared with gt=0 (exclusive): the smallest legal value must still be accepted
    assert DriftPolicy(bias_shift_points=0.001).problems() == []


def test_pbs_accuracy_is_advisory_monitoring_and_drift_runs_per_model_in_the_drift_check():
    # GF-11 / GF-14: the PBS forecast is a sum of feeder forecasts, so there is no PBS model to assess for drift in the
    # accuracy view; drift is assessed per (feeder) model by the scheduled DRIFT_CHECK job, still advisory only.
    svc = (ROOT / "app/features/forecasting/forecast_service.py").read_text()
    raw_body = svc[svc.index("def _accuracy(") : svc.index("def _empty_group(")]
    body = squash(raw_body)
    assert squash("drift=[]") in body and "drift.assess_groups" not in raw_body
    assert "Monitoring only" in raw_body and "never blocks" in raw_body
    assert (
        squash("if h.status is HourStatus.COMPLETE and h.forecast_mw is not None") in body
    )  # GF-15: COMPLETE hours only
    job = squash((ROOT / "app/features/forecasting/drift_job.py").read_text())
    assert squash("drift.assess_groups(groups, {mv.id: mv.evaluation}, policy)") in job
    schemas = squash((ROOT / "app/features/forecasting/api_schemas.py").read_text())
    assert (
        squash("drift: list[DriftFinding] = []") in schemas
        and squash("class DriftFinding") in schemas
    )


def test_drift_never_touches_a_model_or_blocks_anything():
    src = (ROOT / "app/ml/drift.py").read_text()
    for forbidden in (
        "import sqlalchemy",
        "from sqlalchemy",
        "update(",
        "UPDATE",
        "status =",
        "raise ",
    ):
        assert forbidden not in src, (
            forbidden
        )  # pure, read-only, and it never raises into a request


def test_the_drift_settings_are_documented():
    docs = (ROOT.parent / "docs/ml-pipeline.md").read_text()
    deploy = (ROOT.parent / "docs/deployment.md").read_text()
    for f in fields(DriftPolicy):
        assert f"DRIFT_{f.name.upper()}" in deploy, f.name
    assert "## Model drift monitoring" in docs and "worst training week" in docs
