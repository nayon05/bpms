"""Data-quality summary of a PBS-hourly dataset (PURE pandas). Foundation only: simple, explainable
heuristics. These are NOT anomaly detection and make no claim about measurement correctness."""

from datetime import date
from typing import Any

import numpy as np
import pandas as pd

FLAT_RUN_HOURS = 24  # >= 24 identical consecutive usable values is flagged as a 'flat run' (possible stuck value)
_HOUR = pd.Timedelta(hours=1)


def _pct(num: int, den: int) -> float | None:
    return None if den == 0 else round(num * 100.0 / den, 2)


def _longest_gap(ts: np.ndarray, usable: np.ndarray) -> int:
    best = run = 0
    prev = None
    for t, ok in zip(ts, usable, strict=True):
        contiguous = prev is not None and (t - prev) == _HOUR
        if not ok:
            run = run + 1 if (run and contiguous) else 1
            best = max(best, run)
        else:
            run = 0
        prev = t
    return best


def _flat_runs(ts: np.ndarray, vals: np.ndarray, usable: np.ndarray) -> int:
    runs = length = 0
    prev_t = prev_v = None
    for t, v, ok in zip(ts, vals, usable, strict=True):
        if not ok:
            if length >= FLAT_RUN_HOURS:
                runs += 1
            length, prev_t, prev_v = 0, None, None
            continue
        if prev_t is not None and (t - prev_t) == _HOUR and v == prev_v:
            length += 1
        else:
            if length >= FLAT_RUN_HOURS:
                runs += 1
            length = 1
        prev_t, prev_v = t, v
    if length >= FLAT_RUN_HOURS:
        runs += 1
    return runs


def summarize(
    frame: pd.DataFrame, coverage_changes: dict[int, list[date]], key: str = "pbs_id"
) -> list[dict[str, Any]]:
    """One summary per subject: `key` = pbs_id (PBS datasets) or feeder_id (GF feeder datasets)."""
    out: list[dict[str, Any]] = []
    for pbs_id, g in frame.groupby(key):
        g = g.sort_values("ts")
        usable = g["value_usable"].to_numpy()
        ts = g["ts"].to_numpy()
        vals = g["value"].to_numpy(dtype=float)
        n = len(g)
        counts = g["status"].value_counts().to_dict()
        usable_days = g.loc[g["value_usable"], "entry_date"].nunique()
        span_days = int((g["entry_date"].max() - g["entry_date"].min()).days + 1) if n else 0
        v = g.loc[g["value_usable"], "value"]
        out.append(
            {
                key: int(pbs_id),
                "slots": n,
                "usable_hours": int(usable.sum()),
                "completeness_pct": _pct(int(usable.sum()), n),
                "status_counts": {
                    k: int(counts.get(k, 0))
                    for k in ("COMPLETE", "PARTIAL", "MISSING", "OVER_REPORTED")
                },
                "first_ts": g["ts"].iloc[0].isoformat() if n else None,
                "last_ts": g["ts"].iloc[-1].isoformat() if n else None,
                "longest_gap_hours": _longest_gap(ts, usable),
                "zero_values": int((v == 0).sum()),
                "negative_values": int((v < 0).sum()),
                "flat_runs_ge_24h": _flat_runs(ts, vals, usable),
                "value_min": None if v.empty else float(v.min()),
                "value_mean": None if v.empty else round(float(v.mean()), 3),
                "value_max": None if v.empty else float(v.max()),
                "coverage_change_dates": [
                    d.isoformat() for d in coverage_changes.get(int(pbs_id), [])
                ],
                "history": {
                    "usable_days": int(usable_days),
                    "span_days": span_days,
                    "less_than_one_year": span_days < 365,
                    "note": (
                        "Less than one full year: annual seasonality cannot be learned or validated."
                        if span_days < 365
                        else "At least one year of span."
                    ),
                },
            }
        )
    return out
