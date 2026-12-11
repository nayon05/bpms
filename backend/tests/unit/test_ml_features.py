import re
from itertools import pairwise

import numpy as np
import pandas as pd
import pytest

from app.ml.errors import InvalidSeriesError
from app.ml.features import (
    FEATURE_COLUMNS,
    build_features,
    forecast_targets,
    series_from_dataset,
    validate_series,
)
from tests.unit.synth import make_series

H = pd.Timedelta(hours=1)


def test_features_never_use_data_after_the_origin() -> None:
    """Mutate EVERYTHING after a cutoff; no feature of any origin <= cutoff may change."""
    s = make_series(days=30, seed=1)
    cut = 400
    s2 = s.copy()
    s2.iloc[cut + 1 :] = s2.iloc[cut + 1 :] * 7 + 1000  # drastic change to the future
    a, b = build_features(s), build_features(s2)
    keep = a["origin_ts"] <= s.index[cut]
    cols = list(FEATURE_COLUMNS)
    left, right = a.loc[keep, cols].to_numpy(float), b.loc[keep, cols].to_numpy(float)
    assert np.array_equal(left, right, equal_nan=True)
    changed_y = (a.loc[keep, "y"].to_numpy() != b.loc[keep, "y"].to_numpy()) & a.loc[
        keep, "y"
    ].notna().to_numpy()
    assert changed_y.any()  # the guard is meaningful: labels DO change, features do not


def test_label_and_seasonal_alignment() -> None:
    s = make_series(days=20, seed=2)
    f = build_features(s, horizons=(1, 6, 24)).dropna(subset=["y"])
    for _, r in f.sample(200, random_state=0).iterrows():
        assert r["y"] == s[r["target_ts"]]
        assert r["target_ts"] - r["origin_ts"] == r["horizon"] * H
        if not np.isnan(r["seasonal_target_24"]):
            assert r["seasonal_target_24"] == s[r["target_ts"] - 24 * H]
        if not np.isnan(r["seasonal_target_168"]):
            assert r["seasonal_target_168"] == s[r["target_ts"] - 168 * H]
        assert (
            r["origin_ts"] >= r["target_ts"] - 24 * H
        )  # every seasonal reference is at or before the origin
    h24 = f[f["horizon"] == 24].dropna(subset=["seasonal_target_24"])
    assert np.array_equal(h24["seasonal_target_24"].to_numpy(), h24["lag_0"].to_numpy())


def test_rolling_features_are_trailing_windows_ending_at_origin() -> None:
    s = make_series(days=15, seed=3)
    f = build_features(s, horizons=(1,))
    i = 200
    row = f.iloc[i]
    window = s.iloc[i - 23 : i + 1]
    assert abs(row["roll_mean_24"] - window.mean()) < 1e-9
    assert (
        abs(row["roll_max_24"] - window.max()) < 1e-9
        and row["lag_0"] == s.iloc[i]
        and row["lag_3"] == s.iloc[i - 3]
    )
    assert row["completeness_24"] == 1.0


def test_completeness_reflects_missing_hours_and_nan_is_not_filled() -> None:
    s = make_series(days=10, seed=4)
    s.iloc[100:112] = np.nan
    f = build_features(s, horizons=(1,))
    assert abs(f.iloc[111]["completeness_24"] - 12 / 24) < 1e-9
    assert np.isnan(f.iloc[105]["lag_0"])  # a missing hour stays missing, never filled
    assert np.isnan(f.iloc[99]["y"])  # horizon 1 from origin 99 targets hour 100 (missing)


def test_calendar_features_describe_the_target_interval() -> None:
    s = make_series(days=5, seed=5)
    f = build_features(s, horizons=(1,))
    r = f[f["origin_ts"] == pd.Timestamp("2026-01-01 23:00", tz="Asia/Dhaka")].iloc[0]
    assert r["target_hour"] == 0 and r["target_ts"] == pd.Timestamp(
        "2026-01-02 00:00", tz="Asia/Dhaka"
    )
    assert r["target_dow"] == pd.Timestamp("2026-01-02").day_of_week and r["horizon"] == 1


def test_horizon_bounds_and_targets() -> None:
    s = make_series(days=5)
    for bad in ((0,), (25,), ()):
        with pytest.raises(ValueError):
            build_features(s, bad)
    t0 = pd.Timestamp("2026-01-01 10:00", tz="Asia/Dhaka")
    targets = forecast_targets(t0, range(1, 25))
    assert len(targets) == 24 and targets[0] == t0 + H and targets[-1] == t0 + 24 * H
    assert all((b - a) == H for a, b in pairwise(targets))


def test_invalid_series_are_rejected() -> None:
    good = make_series(days=3)
    validate_series(good)
    naive = good.copy()
    naive.index = naive.index.tz_localize(None)
    gap = good.drop(good.index[10])
    neg = good.copy()
    neg.iloc[5] = -1.0
    inf = good.copy()
    inf.iloc[5] = np.inf
    dup = pd.concat([good, good.iloc[:1]])
    unsorted = good.iloc[::-1]
    for bad in (naive, gap, neg, inf, dup, unsorted):
        with pytest.raises(InvalidSeriesError):
            validate_series(bad)


def test_series_from_dataset_reindexes_gaps_to_nan() -> None:
    idx = pd.date_range("2026-01-01", periods=6, freq="h", tz="Asia/Dhaka")
    frame = pd.DataFrame({"pbs_id": 1, "ts": idx.delete([2, 3]), "value": [1.0, 2.0, np.nan, 5.0]})
    other = pd.DataFrame({"pbs_id": 2, "ts": idx[:2], "value": [9.0, 9.0]})
    s = series_from_dataset(pd.concat([frame, other]), 1)
    assert len(s) == 6 and s.isna().tolist() == [False, False, True, True, True, False]
    validate_series(s)


def mutate(src: str, old: str, new: str) -> str:
    """Replace the one occurrence of `old`, whatever the layout (`ruff format` may move spaces and line breaks)."""
    pattern = re.compile(r"\s*".join(re.escape(ch) for ch in old if not ch.isspace()))
    assert len(pattern.findall(src)) == 1, old  # a mutation that hits nothing proves nothing
    return pattern.sub(lambda _: new, src)


def _leaks(source: str) -> bool:
    import types

    mod = types.ModuleType("mutated_features")
    exec(compile(source, "mutated", "exec"), mod.__dict__)  # noqa: S102 - mutation test of our own source
    s = make_series(days=30, seed=1)
    cut = 400
    s2 = s.copy()
    s2.iloc[cut + 1 :] = s2.iloc[cut + 1 :] * 7 + 1000
    a, b = mod.build_features(s), mod.build_features(s2)
    keep = a["origin_ts"] <= s.index[cut]
    cols = list(mod.FEATURE_COLUMNS)
    return not np.array_equal(
        a.loc[keep, cols].to_numpy(float), b.loc[keep, cols].to_numpy(float), equal_nan=True
    )


def test_leakage_guard_actually_detects_deliberate_leaks() -> None:
    """Mutation test: if the guard cannot see these injected leaks, the leakage test above proves nothing."""
    from pathlib import Path

    src = (Path(__file__).resolve().parents[2] / "app/ml/features.py").read_text()
    assert _leaks(src) is False
    mutants = [
        mutate(src, "s.rolling(24, min_periods=12)", "s.rolling(24, min_periods=12, center=True)"),
        mutate(src, "s.shift(24 - h)", "s.shift(-h)"),  # the seasonal target reads the future
        mutate(src, 'base[f"lag_{k}"] = s.shift(k)', 'base[f"lag_{k}"] = s.shift(k - 30)'),
    ]
    for m in mutants:
        assert m != src and _leaks(m) is True
