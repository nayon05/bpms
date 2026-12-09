"""Statistical flags on ONE hourly measure series (PURE pandas/numpy, no framework imports).

Foundation only. A detection is a prompt for human review: it says "this value is unusual
compared with the same hour on previous days" or "this value repeated for a long time". It does NOT
say the value is wrong, and it never changes or excludes data by itself. It needs no demand
definition: it works on whatever measure series the caller passes (for example one feeder's
received_from_grid_mw).

Rules (explainable, deterministic):
* SPIKE: robust z-score |x - median| / scale against the SAME HOUR on the preceding
  ``baseline_days`` days (lags of 24h, 48h, ...). Using the same hour keeps the daily load cycle
  from inflating the spread. Only earlier slots are used, so a flag never depends on the future.
  scale = max(1.4826 * MAD, rel_floor * |median|, abs_floor) so quiet history does not flag noise.
* FLAT_RUN (U-8): a value unchanged for at least ``flat_run_minutes`` of ELAPSED time (possible stuck value); one
  detection per run. Elapsed time = from the start of the first period to the end of the last one, so with 60-minute periods
  24 hours is 24 consecutive identical readings. A run always needs at least two readings (a single reading has nothing to
  be unchanged from), and only CONSECUTIVE periods count: a missing period ends the run.
Missing hours are NaN: they are never imputed and never count as evidence (a gap is not an unchanged reading).
"""
import warnings
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

DETECTOR_VERSION = "robust-mad-1"
RULE_SPIKE = "SPIKE"
RULE_FLAT_RUN = "FLAT_RUN"
RULES = (RULE_SPIKE, RULE_FLAT_RUN)
_MAD_TO_SIGMA = 1.4826
PERIOD_MINUTES = 60  # the series is hourly (`_prepare` enforces on-the-hour slots); the only supported profile today


def flat_run_readings_needed(p: "DetectorParams") -> int:
    """Consecutive identical readings that make a flat run: ceil(threshold / period), and never fewer than two."""
    return max(2, -(-p.flat_run_minutes // PERIOD_MINUTES))


@dataclass(frozen=True)
class DetectorParams:
    baseline_days: int = 7
    min_points: int = 4
    z_threshold: float = 6.0
    rel_floor: float = 0.02
    abs_floor: float = 0.01
    flat_run_minutes: int = 24 * 60          # U-8 elapsed-time threshold; the scan passes the configured version's value
    flat_run_config_version: int | None = None  # the configuration version it came from (stored with every flag)

    def __post_init__(self) -> None:
        if self.min_points < 2 or self.min_points > self.baseline_days:
            raise ValueError("need 2 <= min_points <= baseline_days")
        if self.z_threshold <= 0 or self.rel_floor < 0 or self.abs_floor <= 0:
            raise ValueError("z_threshold and abs_floor must be positive, rel_floor non-negative")
        if self.flat_run_minutes < PERIOD_MINUTES:
            raise ValueError(f"flat_run_minutes must be >= {PERIOD_MINUTES}")

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass(frozen=True)
class Detection:
    rule: str
    ts_start: datetime
    ts_end: datetime
    observed: float
    expected: float | None  # median of the preceding window (SPIKE); None for FLAT_RUN
    score: float  # robust z for SPIKE, elapsed run length in hours for FLAT_RUN
    detail: dict[str, Any] = field(default_factory=dict)


def _prepare(series: pd.Series) -> pd.Series:
    if not isinstance(series.index, pd.DatetimeIndex):
        raise ValueError("series must have a DatetimeIndex")
    if series.index.tz is None:
        raise ValueError("series index must be timezone-aware")
    if not series.index.is_unique:
        raise ValueError("series index has duplicate timestamps")
    if len(series) and not (series.index == series.index.floor("h")).all():
        raise ValueError("series timestamps must be on the hour")
    s = series.astype("float64").sort_index()
    if s.empty:
        return s
    return s.asfreq("h")  # missing hours become NaN; nothing is filled


def _spikes(values: np.ndarray, index: pd.DatetimeIndex, p: DetectorParams) -> list[Detection]:
    n, days = len(values), p.baseline_days
    pad = 24 * days
    padded = np.concatenate([np.full(pad, np.nan), values])
    # column k-1 holds the value k days earlier (NaN before the series starts)
    base = np.column_stack([padded[pad - 24 * k : pad - 24 * k + n] for k in range(1, days + 1)])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN rows are handled by `usable`
        med = np.nanmedian(base, axis=1)
        mad = np.nanmedian(np.abs(base - med[:, None]), axis=1)
    usable = np.sum(~np.isnan(base), axis=1) >= p.min_points
    out: list[Detection] = []
    for i in range(n):
        x = values[i]
        if np.isnan(x) or not usable[i]:
            continue
        scale = max(_MAD_TO_SIGMA * mad[i], p.rel_floor * abs(med[i]), p.abs_floor)
        z = abs(x - med[i]) / scale
        if z >= p.z_threshold:
            ts = index[i].to_pydatetime()
            out.append(Detection(
                RULE_SPIKE, ts, ts, float(x), float(med[i]), round(float(z), 3),
                {"direction": "high" if x > med[i] else "low", "scale": round(float(scale), 6)},
            ))
    return out


def _flat_runs(values: np.ndarray, index: pd.DatetimeIndex, p: DetectorParams) -> list[Detection]:
    out: list[Detection] = []
    needed = flat_run_readings_needed(p)
    i, n = 0, len(values)
    while i < n:
        if np.isnan(values[i]):
            i += 1
            continue
        j = i
        while j + 1 < n and not np.isnan(values[j + 1]) and values[j + 1] == values[i]:
            j += 1
        length = j - i + 1
        if length >= needed:
            elapsed = length * PERIOD_MINUTES
            out.append(Detection(
                RULE_FLAT_RUN, index[i].to_pydatetime(), index[j].to_pydatetime(),
                float(values[i]), None, elapsed / 60,
                {"hours": elapsed // 60, "elapsed_minutes": elapsed, "threshold_minutes": p.flat_run_minutes},
            ))
        i = j + 1
    return out


def detect(series: pd.Series, params: DetectorParams | None = None) -> list[Detection]:
    """Return detections ordered by (ts_start, rule). Pure: the input is never modified."""
    p = params or DetectorParams()
    s = _prepare(series)
    if s.empty:
        return []
    values = s.to_numpy()
    found = _spikes(values, s.index, p) + _flat_runs(values, s.index, p)
    return sorted(found, key=lambda d: (d.ts_start, d.rule))
