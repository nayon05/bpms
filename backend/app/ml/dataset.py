"""Historical PBS-hourly dataset builder. No FastAPI imports.

Pure pandas part (no DB). Database extraction lives in app/ml/extract.py.
Guarantees: entries are taken AS KNOWN at `as_of` (from append-only revisions); each entry keeps the PBS of the
assignment effective on ITS date; gaps are recorded, never filled; partial SUMs are dropped by default.
"""
import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from app.ml.target import FeederAggregation, HourConvention, validate_spec

STATUS_COMPLETE, STATUS_PARTIAL, STATUS_MISSING, STATUS_OVER = "COMPLETE", "PARTIAL", "MISSING", "OVER_REPORTED"
_AGG = {"SUM": "sum", "MEAN": "mean", "MAX": "max"}


@dataclass(frozen=True)
class DatasetConfig:
    target_spec: dict[str, Any]
    feeder_aggregation: str
    eligible_statuses: tuple[str, ...]
    hour_convention: str
    timezone: str = "Asia/Dhaka"
    partial_policy: str = "drop"  # drop: SUM over partially reported feeders is unusable (it would understate)


@dataclass
class DatasetResult:
    frame: pd.DataFrame
    coverage_changes: dict[int, list[date]]
    meta: dict[str, Any] = field(default_factory=dict)


def _day(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s).dt.normalize().astype("datetime64[ns]")


def hour_shift(convention: str) -> int:
    return {HourConvention.HOUR_BEGINNING.value: 0, HourConvention.HOUR_ENDING.value: 1}[convention]


def interval_start(entry_date: pd.Series, entry_hour: pd.Series, convention: str, tz: str) -> pd.Series:
    """Start of the measured interval in the business timezone (tz-aware)."""
    naive = _day(entry_date) + pd.to_timedelta(entry_hour.astype(int) - hour_shift(convention), unit="h")
    return naive.dt.tz_localize(tz)


def evaluate_spec(df: pd.DataFrame, spec: dict[str, Any]) -> pd.Series:
    """Evaluate a validated structured spec. A missing input makes the whole value missing (never zero)."""
    s = validate_spec(spec)
    if s["type"] == "COLUMN":
        return pd.to_numeric(df[s["column"]], errors="coerce").astype(float)
    total: pd.Series | None = None
    for t in s["terms"]:
        part = pd.to_numeric(df[t["column"]], errors="coerce").astype(float) * float(t["coefficient"])
        total = part if total is None else total + part
    assert total is not None
    return total


def expected_feeders(coverage: pd.DataFrame, d_from: date, d_to: date) -> pd.DataFrame:
    """Feeders expected to report per (pbs, date), from assignment coverage. Dates with none are omitted."""
    days = pd.date_range(d_from, d_to, freq="D")
    n = len(days)
    rows: list[pd.DataFrame] = []
    for pbs_id, grp in coverage.groupby("pbs_id"):
        diff = np.zeros(n + 1, dtype=int)
        for r in grp.itertuples():
            start = max(pd.Timestamp(r.effective_from), days[0])
            end = min(pd.Timestamp(r.effective_to) if pd.notna(r.effective_to) else days[-1], days[-1])
            if end < start:
                continue
            diff[(start - days[0]).days] += 1
            diff[(end - days[0]).days + 1] -= 1
        counts = diff.cumsum()[:n]
        keep = counts > 0
        if keep.any():
            rows.append(pd.DataFrame({"pbs_id": int(pbs_id), "entry_date": days[keep].astype("datetime64[ns]"),
                                      "feeders_expected": counts[keep]}))
    if not rows:
        return pd.DataFrame({"pbs_id": pd.Series(dtype=int), "entry_date": pd.Series(dtype="datetime64[ns]"),
                             "feeders_expected": pd.Series(dtype=int)})
    return pd.concat(rows, ignore_index=True)


def build_series(entries: pd.DataFrame, coverage: pd.DataFrame, cfg: DatasetConfig, d_from: date,
                 d_to: date) -> DatasetResult:
    spec = validate_spec(cfg.target_spec)
    agg = _AGG[FeederAggregation(cfg.feeder_aggregation).value]
    exp = expected_feeders(coverage, d_from, d_to)
    slots = exp.merge(pd.DataFrame({"entry_hour": np.arange(24)}), how="cross")

    e = entries[entries["status"].isin(cfg.eligible_statuses)].copy()
    e["entry_date"] = _day(e["entry_date"]) if len(e) else e["entry_date"].astype("datetime64[ns]")
    e["value"] = evaluate_spec(e, spec) if len(e) else pd.Series(dtype=float)
    e = e[e["value"].notna()]  # a feeder without a usable value is NOT reporting
    keys = ["pbs_id", "entry_date", "entry_hour"]
    if len(e):
        g = (e.groupby(keys).agg(value_raw=("value", agg), feeders_reporting=("feeder_id", "nunique"))
             .reset_index())
    else:
        g = pd.DataFrame({"pbs_id": pd.Series(dtype=int), "entry_date": pd.Series(dtype="datetime64[ns]"),
                          "entry_hour": pd.Series(dtype=int), "value_raw": pd.Series(dtype=float),
                          "feeders_reporting": pd.Series(dtype=int)})
    out = slots.merge(g, how="left", on=keys)
    out["feeders_reporting"] = out["feeders_reporting"].fillna(0).astype(int)
    rep, expd = out["feeders_reporting"], out["feeders_expected"]
    out["status"] = np.select([rep == 0, rep < expd, rep > expd],
                              [STATUS_MISSING, STATUS_PARTIAL, STATUS_OVER], default=STATUS_COMPLETE)
    out["value"] = out["value_raw"]
    if cfg.partial_policy == "drop" and agg == "sum":
        out.loc[out["status"] == STATUS_PARTIAL, "value"] = np.nan
    out["value_usable"] = out["value"].notna()
    out["ts"] = interval_start(out["entry_date"], out["entry_hour"], cfg.hour_convention, cfg.timezone)
    out = out.sort_values(["pbs_id", "ts"]).reset_index(drop=True)
    cols = ["pbs_id", "ts", "entry_date", "entry_hour", "value", "value_raw", "feeders_expected",
            "feeders_reporting", "status", "value_usable"]
    out = out[cols]

    changes: dict[int, list[date]] = {}
    for pbs_id, grp in exp.sort_values(["pbs_id", "entry_date"]).groupby("pbs_id"):
        prev = grp["feeders_expected"].shift()
        gap = grp["entry_date"].diff() > pd.Timedelta(days=1)
        flagged = grp[(prev.notna() & (grp["feeders_expected"] != prev)) | gap]
        changes[int(pbs_id)] = [d.date() for d in flagged["entry_date"]]

    meta = {"config": json.loads(json.dumps(asdict(cfg), default=list)), "window": [str(d_from), str(d_to)],
            "rows": int(len(out)), "dataset_hash": dataset_hash(out, cfg)}
    return DatasetResult(frame=out, coverage_changes=changes, meta=meta)


def dataset_hash(frame: pd.DataFrame, cfg: DatasetConfig) -> str:
    """Deterministic fingerprint of the dataset content + configuration (for training-run reproducibility)."""
    canon = frame[["pbs_id", "ts", "value", "feeders_expected", "feeders_reporting", "status"]].copy()
    canon["ts"] = canon["ts"].astype(str)
    canon["value"] = canon["value"].round(6)
    payload = json.dumps(asdict(cfg), sort_keys=True, default=list) + canon.to_csv(index=False, na_rep="")
    return hashlib.sha256(payload.encode()).hexdigest()
