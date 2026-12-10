import numpy as np
import pandas as pd
import pytest

from app.ml.anomaly import (
    RULE_FLAT_RUN, RULE_SPIKE, DetectorParams, detect,
)

START = pd.Timestamp("2026-01-01", tz="Asia/Dhaka")


def make(n: int = 400, seed: int = 1) -> pd.Series:
    rng = np.random.default_rng(seed)
    hours = np.arange(n)
    vals = 50 + 10 * np.sin(2 * np.pi * hours / 24) + rng.normal(0, 0.5, n)
    return pd.Series(vals, index=pd.date_range(START, periods=n, freq="h"))


def test_clean_seasonal_series_has_no_detections():
    assert detect(make()) == []


def test_single_spike_is_flagged_with_expected_and_direction():
    s = make()
    s.iloc[300] = 200.0
    found = detect(s)
    assert [(d.rule, d.ts_start) for d in found] == [(RULE_SPIKE, s.index[300])]
    d = found[0]
    assert d.observed == 200.0 and d.detail["direction"] == "high"
    assert 40 < d.expected < 60 and d.score >= 6


def test_drop_to_zero_is_flagged_low():
    s = make()
    s.iloc[250] = 0.0
    d = detect(s)[0]
    assert d.rule == RULE_SPIKE and d.detail["direction"] == "low"


def test_no_look_ahead_future_values_do_not_change_earlier_detections():
    s = make()
    s.iloc[300] = 200.0
    before = [d for d in detect(s) if d.ts_start <= s.index[300]]
    t = s.copy()
    t.iloc[301:] = 9999.0  # wreck everything after the flagged point
    after = [d for d in detect(t) if d.ts_start <= s.index[300]]
    assert before == after and len(before) == 1


def test_point_itself_is_excluded_from_its_own_baseline():
    s = make()
    s.iloc[300] = 200.0
    lags = s.iloc[[300 - 24 * k for k in range(1, 8)]]
    assert abs(detect(s)[0].expected - float(np.median(lags))) < 1e-9


def test_insufficient_history_flags_nothing():
    s = make(n=100)  # at most 4 days of lags exist for hour 99; need >= min_points usable
    s.iloc[50] = 500.0  # only 2 lags available
    assert detect(s) == []
    assert len(detect(s, DetectorParams(min_points=2))) == 1


def test_missing_hours_are_not_imputed_and_thin_baselines_are_skipped():
    s = make()
    s.iloc[300] = 200.0
    lags = [300 - 24 * k for k in range(1, 8)]
    some = s.copy()
    some.iloc[lags[:3]] = np.nan  # 4 of 7 usable: still enough
    assert len(detect(some)) == 1
    too_few = s.copy()
    too_few.iloc[lags[:4]] = np.nan  # 3 of 7 usable: below min_points
    assert [d for d in detect(too_few) if d.ts_start == s.index[300]] == []
    nan_point = s.copy()
    nan_point.iloc[300] = np.nan
    assert detect(nan_point) == []


def test_quiet_flat_history_does_not_flag_tiny_noise():
    s = pd.Series(10.0, index=pd.date_range(START, periods=300, freq="h"))
    s.iloc[250] = 10.005  # far below the floor-scaled threshold
    assert [d for d in detect(s) if d.rule == RULE_SPIKE] == []


def test_flat_run_reported_once_with_bounds():
    s = make()
    s.iloc[100:130] = 42.0  # 30 identical hours
    runs = [d for d in detect(s) if d.rule == RULE_FLAT_RUN]
    assert len(runs) == 1
    assert runs[0].ts_start == s.index[100] and runs[0].ts_end == s.index[129]
    assert runs[0].score == 30.0 and runs[0].observed == 42.0 and runs[0].expected is None


def test_short_run_and_gap_inside_run_are_not_flat_runs():
    s = make()
    s.iloc[100:110] = 42.0  # 10 hours: too short
    assert [d for d in detect(s) if d.rule == RULE_FLAT_RUN] == []
    s.iloc[200:230] = 42.0
    s.iloc[215] = np.nan  # a missing hour breaks the run into 15 + 14
    assert [d for d in detect(s) if d.rule == RULE_FLAT_RUN] == []


def test_exactly_threshold_length_is_flagged():
    s = make()
    s.iloc[100:124] = 42.0  # exactly 24
    assert len([d for d in detect(s) if d.rule == RULE_FLAT_RUN]) == 1
    s.iloc[100:123] = 42.0
    s.iloc[123] = 41.0
    assert [d for d in detect(s) if d.rule == RULE_FLAT_RUN] == []


def test_results_ordered_and_input_not_modified():
    s = make()
    s.iloc[300] = 200.0
    s.iloc[100:130] = 42.0
    snapshot = s.copy()
    found = detect(s)
    assert [d.ts_start for d in found] == sorted(d.ts_start for d in found)
    pd.testing.assert_series_equal(s, snapshot)


def test_unsorted_input_gives_same_result():
    s = make()
    s.iloc[300] = 200.0
    assert detect(s.sample(frac=1.0, random_state=3)) == detect(s)


def test_input_validation():
    s = make()
    with pytest.raises(ValueError, match="DatetimeIndex"):
        detect(pd.Series([1.0, 2.0]))
    with pytest.raises(ValueError, match="timezone-aware"):
        detect(pd.Series(s.values, index=s.index.tz_localize(None)))
    with pytest.raises(ValueError, match="duplicate"):
        detect(pd.concat([s, s.iloc[:1]]))
    with pytest.raises(ValueError, match="on the 60-minute grid"):
        detect(pd.Series([1.0, 2.0], index=START + pd.to_timedelta([0, 90], unit="min")))
    assert detect(s.iloc[:0]) == []


def test_params_validation():
    for bad in (
        {"baseline_days": 1}, {"min_points": 8}, {"z_threshold": 0}, {"abs_floor": 0},
        {"rel_floor": -1}, {"flat_run_minutes": 59},
    ):
        with pytest.raises(ValueError):
            DetectorParams(**bad)
    assert DetectorParams().as_dict()["baseline_days"] == 7


def test_dropped_rows_are_gaps_not_filled_values():
    s = make()
    s.iloc[300] = 200.0
    lags = [300 - 24 * k for k in range(1, 8)]
    too_few = s.drop(s.index[lags[:4]])  # rows absent from the data, as in real feeds
    assert [d for d in detect(too_few) if d.ts_start == s.index[300]] == []
    flat = make()
    flat.iloc[100:130] = 42.0
    flat = flat.drop(flat.index[115])  # a missing hour must break the run, not be filled
    assert [d for d in detect(flat) if d.rule == RULE_FLAT_RUN] == []


# ---- U-8: elapsed-time threshold -----------------------------------------------------------------------------------
def _flat(n_identical: int, minutes: int, start: int = 100) -> list:
    s = make()
    s.iloc[start:start + n_identical] = 42.0
    return [d for d in detect(s, DetectorParams(flat_run_minutes=minutes)) if d.rule == RULE_FLAT_RUN]


def test_the_threshold_is_elapsed_time_from_first_period_start_to_last_period_end():
    assert len(_flat(12, 12 * 60)) == 1 and _flat(11, 12 * 60) == []      # 12 hourly readings = 12 h elapsed
    run = _flat(30, 12 * 60)[0]
    assert run.score == 30.0 and run.detail == {"hours": 30, "elapsed_minutes": 1800, "threshold_minutes": 720}


def test_a_threshold_between_periods_rounds_up_to_whole_periods():
    assert len(_flat(3, 150)) == 1 and _flat(2, 150) == []                 # 150 min needs 3 readings (180 min elapsed)


def test_a_run_always_needs_two_readings_even_at_the_minimum_threshold():
    from app.ml.anomaly import flat_run_readings_needed
    assert flat_run_readings_needed(DetectorParams(flat_run_minutes=60)) == 2
    assert len(_flat(2, 60)) == 1
    assert flat_run_readings_needed(DetectorParams()) == 24                 # default 24 h = the former 24 readings


def test_a_missing_period_is_not_an_unchanged_reading():
    s = make()
    s.iloc[100:113] = 42.0
    s.iloc[106] = np.nan                                                     # 6 + 6 readings around a gap: never 12
    assert [d for d in detect(s, DetectorParams(flat_run_minutes=12 * 60)) if d.rule == RULE_FLAT_RUN] == []


def test_the_configuration_version_is_part_of_the_recorded_parameters():
    p = DetectorParams(flat_run_minutes=600, flat_run_config_version=3)
    assert p.as_dict()["flat_run_minutes"] == 600 and p.as_dict()["flat_run_config_version"] == 3
    assert "flat_run_hours" not in p.as_dict()


# ---- Task 10 (GATE-1): series on 15/30-minute grids --------------------------------------------------------------------------
def _grid(minutes: int, days: int = 12, seed: int = 3) -> pd.Series:
    per_day = 1440 // minutes
    rng = np.random.default_rng(seed)
    t = np.arange(per_day * days)
    vals = 50 + 10 * np.sin(2 * np.pi * t / per_day) + rng.normal(0, 0.5, len(t))
    return pd.Series(vals, index=pd.date_range(START, periods=len(t), freq=f"{minutes}min"))


def test_a_30_minute_series_compares_the_same_slot_of_earlier_days_and_counts_elapsed_time_by_its_period():
    s = _grid(30)
    s.iloc[48 * 10 + 7] = 500.0                                          # day 10, 03:30
    spikes = [d for d in detect(s, DetectorParams(), 30) if d.rule == RULE_SPIKE]
    assert [d.ts_start for d in spikes] == [s.index[48 * 10 + 7].to_pydatetime()]
    flat = _grid(30)
    flat.iloc[100:104] = 7.0                                             # 4 readings x 30 min = 2 h
    runs = [d for d in detect(flat, DetectorParams(flat_run_minutes=120), 30) if d.rule == RULE_FLAT_RUN]
    assert len(runs) == 1 and runs[0].detail["elapsed_minutes"] == 120 and runs[0].detail["period_minutes"] == 30
    assert [d for d in detect(flat, DetectorParams(flat_run_minutes=150), 30) if d.rule == RULE_FLAT_RUN] == []


def test_the_grid_is_checked_and_only_allowed_lengths_are_accepted():
    from app.ml.anomaly import flat_run_readings_needed
    assert flat_run_readings_needed(DetectorParams(), 15) == 96 and flat_run_readings_needed(DetectorParams(), 30) == 48
    with pytest.raises(ValueError, match="period_minutes"):
        detect(_grid(30), DetectorParams(), 45)
    with pytest.raises(ValueError, match="30-minute grid"):
        detect(_grid(15), DetectorParams(), 30)                          # 15-minute stamps are off a 30-minute grid
    assert detect(_grid(15, days=3), DetectorParams(), 15) is not None


def test_skip_zero_runs_ignores_only_runs_of_exactly_zero():
    s = make()
    s.iloc[100:130] = 0.0
    s.iloc[200:230] = 42.0
    flagged = [d.observed for d in detect(s) if d.rule == RULE_FLAT_RUN]
    assert flagged == [0.0, 42.0]                                               # default: unchanged behaviour
    kept = [d for d in detect(s, skip_zero_runs=True) if d.rule == RULE_FLAT_RUN]
    assert [d.observed for d in kept] == [42.0] and kept[0].ts_start == s.index[200]
    s.iloc[300:330] = 0.001                                                     # near zero is not zero
    assert [d.observed for d in detect(s, skip_zero_runs=True) if d.rule == RULE_FLAT_RUN] == [42.0, 0.001]
    # spikes are untouched by the option
    assert [d for d in detect(s) if d.rule == RULE_SPIKE] == [d for d in detect(s, skip_zero_runs=True) if d.rule == RULE_SPIKE]
