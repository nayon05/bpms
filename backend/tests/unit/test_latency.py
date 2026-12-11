"""Data-entry latency (app.ml.features / evaluation / pipeline): features must depend only on what is KNOWN at the forecast moment.
Everything here is executed (pandas / scikit-learn); no database."""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.ml import features as F
from app.ml.evaluation import EvalConfig, evaluate_series
from app.ml.pipeline import (
    DEGRADED,
    OK,
    STALE,
    assess_input_quality,
    forecast_from_series,
    train_candidate,
)
from tests.unit.source_text import squash
from tests.unit.synth import make_series

ROOT = Path(__file__).resolve().parents[2]
HS = (1, 6, 12, 18, 24)
KNOWN = [
    c
    for c in F.FEATURE_COLUMNS
    if c.startswith(("lag_", "roll_", "completeness", "seasonal_target"))
]
IDX = pd.date_range("2026-01-01", periods=600, freq="h", tz="Asia/Dhaka")
RAMP = pd.Series(
    np.arange(600.0) + 10.0, index=IDX
)  # value = position + 10: every reference is identifiable


def row(frame: pd.DataFrame, pos: int, h: int) -> pd.Series:
    return frame[(frame["origin_ts"] == IDX[pos]) & (frame["horizon"] == h)].iloc[0]


# --------------------------------------------------------------------------- the invariant, by perturbation


@pytest.mark.parametrize("latency", [0, 1, 6, 23, 24, 48])
def test_features_at_a_forecast_moment_ignore_everything_after_the_information_cutoff(latency):
    s = make_series(days=30, seed=3)
    base = F.build_features(s, HS, latency)
    for pos in (250, 400, 555):
        poisoned = s.copy()
        poisoned.iloc[pos - latency + 1 :] += (
            1000.0  # every value later than origin - latency is rewritten
        )
        other = F.build_features(poisoned, HS, latency)
        for h in HS:
            a, b = row(base, pos, h), row(other, pos, h)
            for col in KNOWN:
                assert (a[col] == b[col]) or (np.isnan(a[col]) and np.isnan(b[col])), (
                    latency,
                    pos,
                    h,
                    col,
                )


@pytest.mark.parametrize("latency", [0, 6, 24])
def test_the_perturbation_check_is_not_vacuous_the_newest_known_value_does_move_the_features(
    latency,
):
    s = make_series(days=30, seed=3)
    pos = 400
    poisoned = s.copy()
    poisoned.iloc[pos - latency] += (
        1000.0  # exactly the newest value that IS known at the forecast moment
    )
    a, b = F.build_features(s, (1,), latency), F.build_features(poisoned, (1,), latency)
    assert row(a, pos, 1)["lag_0"] != row(b, pos, 1)["lag_0"]
    assert row(a, pos, 1)["roll_mean_24"] != row(b, pos, 1)["roll_mean_24"]


# ----------------------------------------------------------------------------------------- exact references


@pytest.mark.parametrize("latency", [0, 1, 6, 12, 23, 24, 30, 48])
def test_the_same_hour_yesterday_is_used_only_when_it_has_already_been_entered(latency):
    f = F.build_features(RAMP, HS, latency)
    pos = 300
    for h in HS:
        v = row(f, pos, h)["seasonal_target_24"]
        if h + latency <= 24:
            assert v == RAMP.iloc[pos + h - 24], (latency, h)  # the value at target - 24, exactly
        else:
            assert np.isnan(v), (latency, h)  # it would be later than origin - latency: unknown


@pytest.mark.parametrize("latency", [0, 24, 48])
def test_the_same_hour_last_week_is_always_available_up_to_the_maximum_latency(latency):
    f = F.build_features(RAMP, HS, latency)
    for h in HS:
        assert row(f, 300, h)["seasonal_target_168"] == RAMP.iloc[300 + h - 168]


@pytest.mark.parametrize("latency", [0, 1, 6, 24])
def test_lags_and_rolling_windows_end_at_origin_minus_latency(latency):
    f = F.build_features(RAMP, (1,), latency)
    pos = 400
    r = row(f, pos, 1)
    for k in F.LAGS_FROM_ORIGIN:
        assert r[f"lag_{k}"] == RAMP.iloc[pos - latency - k], (latency, k)
    assert r["roll_mean_24"] == pytest.approx(
        RAMP.iloc[pos - latency - 23 : pos - latency + 1].mean()
    )
    assert r["roll_mean_168"] == pytest.approx(
        RAMP.iloc[pos - latency - 167 : pos - latency + 1].mean()
    )
    assert r["completeness_24"] == 1.0


def test_zero_latency_is_the_original_behaviour():
    f = F.build_features(RAMP, HS)
    assert f.equals(F.build_features(RAMP, HS, 0))
    r = row(f, 300, 24)
    assert (
        r["lag_0"] == RAMP.iloc[300] and r["seasonal_target_24"] == RAMP.iloc[300]
    )  # h = 24: target - 24 is the origin itself
    assert row(f, 300, 1)["y"] == RAMP.iloc[301]


def test_the_label_is_always_the_value_h_hours_after_the_forecast_moment():
    for latency in (0, 6, 24):
        f = F.build_features(RAMP, HS, latency)
        for h in HS:
            assert row(f, 300, h)["y"] == RAMP.iloc[300 + h]
            assert row(f, 300, h)["target_ts"] == IDX[300] + h * F.HOUR


@pytest.mark.parametrize("bad", [-1, 49, 100, 1.5, "6", None, True])
def test_a_latency_outside_the_supported_range_or_not_a_whole_number_is_refused(bad):
    with pytest.raises(ValueError, match="latency_hours"):
        F.build_features(RAMP, (1,), bad)


def test_numpy_integers_are_accepted_and_the_maximum_is_pinned_to_the_setting():
    F.build_features(RAMP, (1,), np.int64(6))
    cfg = (ROOT / "app/config.py").read_text()
    assert (
        F.MAX_LATENCY_HOURS == 48
        and "forecast_data_latency_hours: int = Field(default=0, ge=0, le=48)" in cfg
    )


def test_forecast_origin_adds_the_latency_to_the_newest_entered_hour():
    last = pd.Timestamp("2026-03-01 10:00", tz="Asia/Dhaka")
    assert F.forecast_origin(last) == last and F.forecast_origin(last, 6) == pd.Timestamp(
        "2026-03-01 16:00", tz="Asia/Dhaka"
    )
    assert F.forecast_origin(last, 6).tzinfo is not None


# ------------------------------------------------------------------------------------------------------ evaluation

CFG = dict(horizons=(1, 6, 24), max_folds=3, min_train_rows=200)


def test_training_labels_inside_the_latency_window_are_purged_from_every_fold():
    s = make_series(days=60, seed=21)
    plain = evaluate_series(s, EvalConfig(**CFG))
    late = evaluate_series(s, EvalConfig(**CFG, data_latency_hours=12))
    for a, b in zip(plain["folds"], late["folds"], strict=True):
        assert 0 < a["n_train"] - b["n_train"] <= 12 * len(CFG["horizons"]), (
            a["n_train"],
            b["n_train"],
        )
    assert plain["data_latency_hours"] == 0 and late["data_latency_hours"] == 12


def test_the_evaluation_states_the_latency_assumption_honestly_and_the_day_baseline_loses_its_long_horizons():
    s = make_series(days=75, seed=9)
    zero = evaluate_series(s, EvalConfig(**CFG))
    six = evaluate_series(s, EvalConfig(**CFG, data_latency_hours=6))
    assert any("assumed immediate" in x for x in zero["limitations"])
    note = next(x for x in six["limitations"] if "arrive 6 h late" in x)
    assert (
        "horizons above 18 h" in note
        and "effective lead time is horizon + 6 h" in note
        and "verify it against real entry timestamps" in note
    )
    assert not any("assumed immediate" in x for x in six["limitations"])
    assert (
        six["comparison"]["seasonal_day"]["rows"] < zero["comparison"]["seasonal_day"]["rows"]
    )  # h = 24 has no day reference at L = 6


def test_the_evaluation_refuses_an_unsupported_latency():
    with pytest.raises(ValueError, match="data_latency_hours"):
        evaluate_series(make_series(days=60, seed=21), EvalConfig(**CFG, data_latency_hours=49))


# --------------------------------------------------------------------------------------------------------- forecasting


def trained(latency: int):  # type: ignore[no-untyped-def]
    s = make_series(days=60, seed=21)
    return s, train_candidate(s, EvalConfig(**CFG, data_latency_hours=latency))


def test_a_model_remembers_the_latency_it_was_trained_with():
    _, out = trained(6)
    assert out.data_latency_hours == 6 and out.evaluation["data_latency_hours"] == 6
    assert trained(0)[1].data_latency_hours == 0


def test_forecasts_start_latency_hours_after_the_newest_entered_hour():
    s, out = trained(6)
    last = s.last_valid_index()
    now = last + pd.Timedelta(hours=7)  # the newest hour became available just now
    late = forecast_from_series(out.model, s, (1, 6, 24), now, 12, latency_hours=6)
    assert late.origin_ts == last + 6 * F.HOUR and late.quality_status == OK
    assert [(h, t) for h, t, _ in late.rows] == [
        (h, late.origin_ts + h * F.HOUR) for h in (1, 6, 24)
    ]
    assert all(np.isfinite(p) and p >= 0 for _, _, p in late.rows)
    plain_s, plain = trained(0)
    now0 = plain_s.last_valid_index() + pd.Timedelta(hours=1)
    assert (
        forecast_from_series(plain.model, plain_s, (1, 6, 24), now0, 12).origin_ts
        == plain_s.last_valid_index()
    )


def test_the_model_is_fed_features_computed_as_of_the_information_cutoff():
    import app.ml.pipeline as pipeline

    s, out = trained(6)
    last = s.last_valid_index()
    seen = []
    original = pipeline.predict_with

    def spy(model, rows, n_jobs, columns=None):  # type: ignore[no-untyped-def]
        seen.append(rows.copy())
        return original(model, rows, n_jobs, columns)

    pipeline.predict_with = spy
    try:
        fo = forecast_from_series(
            out.model, s, (1, 6, 24), last + pd.Timedelta(hours=7), 12, latency_hours=6
        )
    finally:
        pipeline.predict_with = original
    rows = seen[0].set_index("horizon")
    assert (rows["origin_ts"] == fo.origin_ts).all()
    assert (rows["lag_0"] == s.loc[last]).all()  # the newest ENTERED value, not the NaN-padded tail
    assert rows["lag_6"].iloc[0] == s.loc[last - 6 * F.HOUR]
    assert not np.isnan(rows.loc[1, "seasonal_target_24"]) and not np.isnan(
        rows.loc[6, "seasonal_target_24"]
    )  # 1 + 6 <= 24, 6 + 6 <= 24
    assert np.isnan(rows.loc[24, "seasonal_target_24"])  # 24 + 6 > 24: that hour is not entered yet
    assert rows.loc[1, "seasonal_target_24"] == s.loc[fo.origin_ts + F.HOUR - 24 * F.HOUR]


def test_the_expected_delay_is_not_mistaken_for_staleness_or_missing_data():
    s, _ = trained(6)
    last = s.last_valid_index()
    origin = last + 6 * F.HOUR
    now = origin + F.HOUR
    assert (
        assess_input_quality(s, origin, now, 12, info_end=last) == OK
    )  # data are exactly as late as configured
    assert (
        assess_input_quality(s, origin, now + 30 * F.HOUR, 12, info_end=last) == STALE
    )  # ... but 30 h later they ARE stale
    padded = s.reindex(pd.date_range(s.index[0], origin, freq="h"))
    assert (
        assess_input_quality(padded, origin, now, 12) == DEGRADED
    )  # without info_end the 6 expected NaN hours look like a gap


# ------------------------------------------------------------------------------------------------- wiring and docs


def test_the_worker_trains_with_the_configured_latency_and_forecasts_with_the_models_own():
    tasks = squash((ROOT / "app/ml/tasks.py").read_text())
    assert squash("data_latency_hours=settings.forecast_data_latency_hours") in tasks
    assert squash('"data_latency_hours": out.data_latency_hours') in tasks
    assert (
        squash('latency_hours=int(mv.feature_spec.get("data_latency_hours") or 0)') in tasks
    )  # an older model has no key: 0, as before
    overridable = tasks.split("ALLOWED_EVAL_OVERRIDES=")[1].split("}")[0]
    assert (
        "max_folds" in overridable and '"data_latency_hours"' not in overridable
    )  # not overridable per training request


def test_the_latency_setting_is_documented():
    env = (ROOT.parent / ".env.example").read_text()
    docs = (ROOT.parent / "docs/ml-pipeline.md").read_text()
    deploy = (ROOT.parent / "docs/deployment.md").read_text()
    assert "FORECAST_DATA_LATENCY_HOURS=0" in env and "FORECAST_DATA_LATENCY_HOURS" in deploy
    assert "## Data-entry latency" in docs and re.search(r"effective lead time", docs)
