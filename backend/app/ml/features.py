"""Leakage-safe feature construction for PBS-hourly series (PURE pandas; no DB, no FastAPI).

Forecast problem: at ORIGIN time t (the last interval whose value is known) predict the value of the interval at
t+h for h in 1..24. Every feature of a row uses ONLY observations with timestamp <= origin. Calendar features describe
the TARGET interval (known in advance). Nothing derived from future actuals, future corrections or future assignments.

DATA-ENTRY LATENCY (`latency_hours` = L, default 0). Operators enter hours late. With L > 0 the newest value known at the
forecast moment t is the one at t - L, so every lag / rolling / completeness feature is computed AS OF t - L, and the seasonal
reference "the same hour yesterday" (value at target - 24) is NaN whenever target - 24 would be later than t - L, i.e. for h + L > 24.
The effective lead time of a forecast is therefore h + L. L = 0 reproduces the original behaviour exactly. The value of L is a business
fact (how late entries really arrive): it is configured, never guessed, and the model remembers the L it was trained with.
HOLIDAYS (D-07): with a `HolidayContext` (app.ml.holidays) one more calendar column, `target_is_holiday`, describes the target
interval from the central calendar revision the caller pinned; NaN outside the declared coverage (unknown, never 'no holiday').
Without one the column is absent and the features are exactly the pre-D-07 ones (models trained before D-07 keep their columns).
"""

import numbers
from collections.abc import Iterable

import numpy as np
import pandas as pd

from app.ml.errors import InvalidSeriesError
from app.ml.holidays import HOLIDAY_COLUMN, HolidayContext, holiday_flags

MAX_HORIZON = 24
MAX_LATENCY_HOURS = 48  # pinned to the Settings bound by a test
LAGS_FROM_ORIGIN = (0, 1, 2, 3, 6, 12, 23, 24, 47, 167)
HOUR = pd.Timedelta(hours=1)

FEATURE_COLUMNS: tuple[str, ...] = (
    *(f"lag_{k}" for k in LAGS_FROM_ORIGIN),
    "roll_mean_24",
    "roll_std_24",
    "roll_min_24",
    "roll_max_24",
    "roll_mean_168",
    "completeness_24",
    "seasonal_target_24",
    "seasonal_target_168",
    "horizon",
    "target_hour",
    "target_dow",
    "target_month",
    "target_is_weekend",
    "target_hour_sin",
    "target_hour_cos",
)
HOLIDAY_FEATURE_COLUMNS: tuple[str, ...] = (*FEATURE_COLUMNS, HOLIDAY_COLUMN)


def feature_columns_for(with_holidays: bool) -> list[str]:
    return list(HOLIDAY_FEATURE_COLUMNS if with_holidays else FEATURE_COLUMNS)


def checked_feature_columns(stored: object) -> list[str]:
    """The feature list a stored model was trained with; only the two known sets are accepted (never arbitrary columns).
    A missing list (None) can only come from before D-07, since every holiday-aware model records its list: the base set."""
    if stored is None:
        return list(FEATURE_COLUMNS)
    if stored == list(FEATURE_COLUMNS) or stored == list(HOLIDAY_FEATURE_COLUMNS):
        return list(stored)
    raise InvalidSeriesError("the model's stored feature columns are not a known feature set")


def validate_series(s: pd.Series) -> None:
    if not isinstance(s.index, pd.DatetimeIndex) or s.index.tz is None:
        raise InvalidSeriesError("series index must be a timezone-aware DatetimeIndex")
    if len(s) and (not s.index.is_unique or not s.index.is_monotonic_increasing):
        raise InvalidSeriesError("series index must be unique and sorted")
    if len(s) > 1 and (s.index.to_series().diff().dropna() != HOUR).any():
        raise InvalidSeriesError("series must be a regular hourly grid (use NaN for missing hours)")
    vals = pd.to_numeric(s, errors="coerce").to_numpy(dtype=float)
    if np.isinf(vals).any():
        raise InvalidSeriesError("series contains infinite values")
    if (vals[~np.isnan(vals)] < 0).any():
        raise InvalidSeriesError("series contains negative values (power is non-negative)")


def series_from_dataset(frame: pd.DataFrame, pbs_id: int) -> pd.Series:
    """Dataset frame (app.ml.dataset) -> regular hourly series; unusable or absent hours become NaN."""
    return series_of(frame[frame["pbs_id"] == pbs_id])


def series_of(frame: pd.DataFrame) -> pd.Series:
    """A ONE-subject dataset frame (a PBS slice, or a GF feeder dataset) -> regular hourly series; unusable hours become NaN."""
    g = frame.sort_values("ts")
    if g.empty:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    s = g.set_index("ts")["value"].astype(float)
    return s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="h"))


def forecast_targets(origin: pd.Timestamp, horizons: Iterable[int]) -> list[pd.Timestamp]:
    """Target interval start for each horizon (absolute hours, correct across any timezone)."""
    return [origin + h * HOUR for h in horizons]


def forecast_origin(last_known: pd.Timestamp, latency_hours: int = 0) -> pd.Timestamp:
    """The forecast moment for a series whose newest entered interval starts at `last_known`: that interval is `latency_hours` old."""
    return last_known + latency_hours * HOUR


def build_features(
    series: pd.Series,
    horizons: Iterable[int] = range(1, MAX_HORIZON + 1),
    latency_hours: int = 0,
    holidays: HolidayContext | None = None,
) -> pd.DataFrame:
    """One row per (origin, horizon). Rows near the end have NaN `y` (target not observed); callers drop them.

    Invariant (tested by perturbation): every non-label column of the row for origin t depends only on series values at or before
    t - latency_hours, apart from calendar columns, which describe the target interval and are known in advance."""
    hs = sorted({int(h) for h in horizons})
    if not hs or hs[0] < 1 or hs[-1] > MAX_HORIZON:
        raise ValueError(f"horizons must be within 1..{MAX_HORIZON}")
    if (
        not isinstance(latency_hours, numbers.Integral)
        or isinstance(latency_hours, bool)
        or not 0 <= latency_hours <= MAX_LATENCY_HOURS
    ):
        raise ValueError(f"latency_hours must be an integer within 0..{MAX_LATENCY_HOURS}")
    validate_series(series)
    s = series.astype(float)
    base = pd.DataFrame(index=s.index)
    for k in LAGS_FROM_ORIGIN:
        base[f"lag_{k}"] = s.shift(k)  # value at origin - k
    r24, r168 = s.rolling(24, min_periods=12), s.rolling(168, min_periods=84)
    base["roll_mean_24"], base["roll_std_24"] = r24.mean(), r24.std()
    base["roll_min_24"], base["roll_max_24"] = r24.min(), r24.max()
    base["roll_mean_168"] = r168.mean()  # windows END at the origin (inclusive): past only
    base["completeness_24"] = s.notna().astype(float).rolling(24, min_periods=1).sum() / 24.0
    if latency_hours:
        base = base.shift(latency_hours)  # as of origin - L: the newest L hours are not entered yet
    frames: list[pd.DataFrame] = []
    for h in hs:
        f = base.copy()
        f["origin_ts"] = s.index
        f["target_ts"] = s.index + h * HOUR
        f["horizon"] = h
        f["seasonal_target_24"] = (
            s.shift(24 - h) if h + latency_hours <= 24 else np.nan
        )  # value at target-24, if already entered
        f["seasonal_target_168"] = (
            s.shift(168 - h) if h + latency_hours <= 168 else np.nan
        )  # value at target-168
        f["y"] = s.shift(-h)  # the label: the only column that looks forward
        t = f["target_ts"]
        f["target_hour"], f["target_dow"], f["target_month"] = (
            t.dt.hour,
            t.dt.day_of_week,
            t.dt.month,
        )
        f["target_is_weekend"] = (t.dt.day_of_week >= 5).astype(int)
        f["target_hour_sin"], f["target_hour_cos"] = (
            np.sin(2 * np.pi * t.dt.hour / 24),
            np.cos(2 * np.pi * t.dt.hour / 24),
        )
        if holidays is not None:
            f[HOLIDAY_COLUMN] = holiday_flags(t, holidays).to_numpy()
        frames.append(f)
    return pd.concat(frames, ignore_index=True)
