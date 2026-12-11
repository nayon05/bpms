"""Historical PBS-hourly dataset builder. No FastAPI imports.

Pure pandas part (no DB). Database extraction lives in app/ml/extract.py.
Guarantees: entries are taken AS KNOWN at `as_of` (from append-only revisions); each entry keeps the PBS of the
assignment effective on ITS date; gaps are recorded, never filled; partial SUMs are dropped by default.

Time axis (Task 9, Task 10 GATE-2): the series is HOURLY on the Asia/Dhaka clock. An entry is placed by its own
`period_start_at` (NOT NULL since migration 0035). A feeder's value for a clock hour is the MEAN of its periods in that hour, and
only when every period of the hour is present (same length, count x length = 60 minutes); otherwise the feeder did not report
that hour (never partly filled). On the 00:00/60-minute grid a feeder-hour is exactly one entry.
The expected slots of an operational date D are the clock hours whose START lies in [start of D, start of D+1), where each start
comes from the PBS's operational schedule on that date (`day_starts`; no assignment = 00:00, U-1) via the operational-time engine.
So a 06:00 day owns 06:00..05:00, a U-5 switch to an earlier day start ends the old day at the new day's start, and every clock
hour belongs to exactly one operational date. The target's hour convention never places values (U-1/U-2): anything other than
HOUR_BEGINNING is refused. `entry_date` in the output is the operational date and `entry_hour` the clock hour of `ts`.
"""

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from app.ml.target import (
    FeederAggregation,
    check_hour_convention,
    check_no_mixed_demand,
    validate_spec,
)
from app.shared.operational_time import operational_day_start_utc

STATUS_COMPLETE, STATUS_PARTIAL, STATUS_MISSING, STATUS_OVER = (
    "COMPLETE",
    "PARTIAL",
    "MISSING",
    "OVER_REPORTED",
)
_AGG = {"SUM": "sum", "MEAN": "mean", "MAX": "max"}


@dataclass(frozen=True)
class DatasetConfig:
    target_spec: dict[str, Any]
    feeder_aggregation: str
    eligible_statuses: tuple[str, ...]
    hour_convention: str
    timezone: str = "Asia/Dhaka"
    partial_policy: str = (
        "drop"  # drop: SUM over partially reported feeders is unusable (it would understate)
    )


@dataclass
class DatasetResult:
    frame: pd.DataFrame
    coverage_changes: dict[int, list[date]]
    meta: dict[str, Any] = field(default_factory=dict)


def _instants(values: pd.Series, tz: str) -> pd.Series:
    """Aware instants in `tz` at nanosecond resolution (one dtype on both sides of a merge)."""
    return pd.to_datetime(values, utc=True).dt.tz_convert(tz).astype(f"datetime64[ns, {tz}]")


def _day_start_minutes(
    day_starts: pd.DataFrame | None, pbs_ids: pd.Series, days: pd.Series
) -> np.ndarray:
    """The schedule day start (minutes after local midnight) of each (pbs, operational date); 0 where no schedule applies (U-1)."""
    out = np.zeros(len(days), dtype=int)
    if day_starts is None or day_starts.empty:
        return out
    d = pd.to_datetime(days).to_numpy()
    p = pbs_ids.to_numpy()
    for r in day_starts.itertuples():
        start = np.datetime64(pd.Timestamp(r.effective_from))
        end = np.datetime64(pd.Timestamp(r.effective_to)) if pd.notna(r.effective_to) else None
        hit = (p == r.pbs_id) & (d >= start) & ((d <= end) if end is not None else True)
        out[hit] = int(r.day_start_minute)
    return out


def hour_slots(exp: pd.DataFrame, day_starts: pd.DataFrame | None, tz: str) -> pd.DataFrame:
    """The clock-hour slots of every (pbs_id, entry_date) row of `exp` (other columns are carried along): the hours whose start
    lies in [start of the operational date, start of the next one), both from the PBS's schedule (Task 10, U-5)."""
    if exp.empty:
        return exp.assign(
            ts=pd.Series(dtype=f"datetime64[ns, {tz}]"), entry_hour=pd.Series(dtype=int)
        )
    days = exp["entry_date"]
    s_now = _day_start_minutes(day_starts, exp["pbs_id"], days)
    s_next = _day_start_minutes(day_starts, exp["pbs_id"], days + pd.Timedelta(days=1))
    cache: dict[tuple[date, int], datetime] = {}

    def anchor(day: pd.Timestamp, minute: int) -> datetime:
        key = (day.date(), int(minute))
        if key not in cache:
            cache[key] = operational_day_start_utc(key[0], key[1], tz)
        return cache[key]

    starts = _instants(pd.Series([anchor(d, m) for d, m in zip(days, s_now, strict=True)]), tz)
    ends = _instants(
        pd.Series([anchor(d + pd.Timedelta(days=1), m) for d, m in zip(days, s_next, strict=True)]),
        tz,
    )
    first = starts.dt.ceil("h")
    counts = np.ceil((ends - first) / pd.Timedelta(hours=1)).clip(lower=0).astype(int).to_numpy()
    rep = exp.loc[exp.index.repeat(counts)].reset_index(drop=True)
    offsets = (
        np.concatenate([np.arange(n) for n in counts]) if counts.sum() else np.array([], dtype=int)
    )
    base = (
        first.dt.tz_convert("UTC").dt.tz_localize(None).to_numpy()
    )  # naive UTC datetime64: vectorized arithmetic
    stamps = np.repeat(base, counts) + offsets.astype("timedelta64[h]")
    rep["ts"] = _instants(pd.Series(pd.DatetimeIndex(stamps).tz_localize("UTC")), tz)
    rep["entry_hour"] = rep["ts"].dt.hour
    return rep


def feeder_hours(e: pd.DataFrame, tz: str) -> pd.DataFrame:
    """GATE-2: per (pbs_id, feeder_id, clock hour) the mean of the feeder's usable period values, kept only when the hour is
    complete (every period present, all of one length, together 60 minutes). Columns: pbs_id, feeder_id, ts, value."""
    start = _instants(e["period_start_at"], tz)
    minutes = (_instants(e["period_end_at"], tz) - start) / pd.Timedelta(minutes=1)
    f = pd.DataFrame(
        {
            "pbs_id": e["pbs_id"].to_numpy(),
            "feeder_id": e["feeder_id"].to_numpy(),
            "ts": start.dt.floor("h"),
            "minutes": minutes.to_numpy(),
            "value": e["value"].to_numpy(),
        }
    )
    g = (
        f.groupby(["pbs_id", "feeder_id", "ts"])
        .agg(
            n=("value", "size"),
            lo=("minutes", "min"),
            hi=("minutes", "max"),
            value=("value", "mean"),
        )
        .reset_index()
    )
    complete = (g["lo"] == g["hi"]) & (g["n"] * g["hi"] == 60)
    return g.loc[complete, ["pbs_id", "feeder_id", "ts", "value"]]


def evaluate_spec(df: pd.DataFrame, spec: dict[str, Any]) -> pd.Series:
    """Evaluate a validated structured spec. A missing input makes the whole value missing (never zero)."""
    s = validate_spec(spec)
    if s["type"] == "COLUMN":
        return pd.to_numeric(df[s["column"]], errors="coerce").astype(float)
    total: pd.Series | None = None
    for t in s["terms"]:
        part = pd.to_numeric(df[t["column"]], errors="coerce").astype(float) * float(
            t["coefficient"]
        )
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
            end = min(
                pd.Timestamp(r.effective_to) if pd.notna(r.effective_to) else days[-1], days[-1]
            )
            if end < start:
                continue
            diff[(start - days[0]).days] += 1
            diff[(end - days[0]).days + 1] -= 1
        counts = diff.cumsum()[:n]
        keep = counts > 0
        if keep.any():
            rows.append(
                pd.DataFrame(
                    {
                        "pbs_id": int(pbs_id),
                        "entry_date": days[keep].astype("datetime64[ns]"),
                        "feeders_expected": counts[keep],
                    }
                )
            )
    if not rows:
        return pd.DataFrame(
            {
                "pbs_id": pd.Series(dtype=int),
                "entry_date": pd.Series(dtype="datetime64[ns]"),
                "feeders_expected": pd.Series(dtype=int),
            }
        )
    return pd.concat(rows, ignore_index=True)


def build_series(
    entries: pd.DataFrame,
    coverage: pd.DataFrame,
    cfg: DatasetConfig,
    d_from: date,
    d_to: date,
    day_starts: pd.DataFrame | None = None,
) -> DatasetResult:
    """`day_starts`: the PBS operational schedules (pbs_id, effective_from, effective_to, day_start_minute); None = every day
    starts at 00:00 (U-1)."""
    spec = validate_spec(cfg.target_spec)
    check_no_mixed_demand(
        spec
    )  # DEM-1: entered and derived demand never mix in a dataset (training, evaluation, quality)
    agg = _AGG[FeederAggregation(cfg.feeder_aggregation).value]
    check_hour_convention(cfg.hour_convention or None)  # U-1/U-2 (SpecError)
    exp = expected_feeders(coverage, d_from, d_to)
    slots = hour_slots(exp, day_starts, cfg.timezone)

    e = entries[entries["status"].isin(cfg.eligible_statuses)].copy()
    e["value"] = evaluate_spec(e, spec) if len(e) else pd.Series(dtype=float)
    e = e[
        e["value"].notna()
    ]  # a period without a usable value leaves its feeder-hour incomplete: NOT reporting
    keys = ["pbs_id", "ts"]
    fh = feeder_hours(e, cfg.timezone) if len(e) else pd.DataFrame()
    if len(fh):
        g = (
            fh.groupby(keys)
            .agg(value_raw=("value", agg), feeders_reporting=("feeder_id", "nunique"))
            .reset_index()
        )
    else:
        g = pd.DataFrame(
            {
                "pbs_id": pd.Series(dtype=int),
                "ts": pd.Series(dtype=f"datetime64[ns, {cfg.timezone}]"),
                "value_raw": pd.Series(dtype=float),
                "feeders_reporting": pd.Series(dtype=int),
            }
        )
    out = slots.merge(g, how="left", on=keys)
    out["feeders_reporting"] = out["feeders_reporting"].fillna(0).astype(int)
    rep, expd = out["feeders_reporting"], out["feeders_expected"]
    out["status"] = np.select(
        [rep == 0, rep < expd, rep > expd],
        [STATUS_MISSING, STATUS_PARTIAL, STATUS_OVER],
        default=STATUS_COMPLETE,
    )
    out["value"] = out["value_raw"]
    if cfg.partial_policy == "drop" and agg == "sum":
        out.loc[out["status"] == STATUS_PARTIAL, "value"] = np.nan
    out["value_usable"] = out["value"].notna()
    out = out.sort_values(["pbs_id", "ts"]).reset_index(drop=True)
    cols = [
        "pbs_id",
        "ts",
        "entry_date",
        "entry_hour",
        "value",
        "value_raw",
        "feeders_expected",
        "feeders_reporting",
        "status",
        "value_usable",
    ]
    out = out[cols]

    changes: dict[int, list[date]] = {}
    for pbs_id, grp in exp.sort_values(["pbs_id", "entry_date"]).groupby("pbs_id"):
        prev = grp["feeders_expected"].shift()
        gap = grp["entry_date"].diff() > pd.Timedelta(days=1)
        flagged = grp[(prev.notna() & (grp["feeders_expected"] != prev)) | gap]
        changes[int(pbs_id)] = [d.date() for d in flagged["entry_date"]]

    meta = {
        "config": json.loads(json.dumps(asdict(cfg), default=list)),
        "window": [str(d_from), str(d_to)],
        "rows": int(len(out)),
        "dataset_hash": dataset_hash(out, cfg),
    }
    return DatasetResult(frame=out, coverage_changes=changes, meta=meta)


def feeder_coverage_days(
    coverage: pd.DataFrame, feeder_id: int, d_from: date, d_to: date
) -> pd.DataFrame:
    """GF: the operational dates of [d_from, d_to] on which `feeder_id` has an effective PBS assignment (inclusive ranges), with
    that PBS. Assignments of one feeder never overlap (exclusion constraint); should two rows still claim a date, the later
    assignment (larger effective_from) wins. Columns: pbs_id, entry_date (datetime64), feeders_expected (= 1)."""
    days = pd.date_range(d_from, d_to, freq="D")
    owner = pd.Series(pd.NA, index=days, dtype="Int64")
    rows = coverage[coverage["feeder_id"] == feeder_id] if len(coverage) else coverage
    for r in rows.sort_values("effective_from").itertuples() if len(rows) else ():
        start = max(pd.Timestamp(r.effective_from), days[0])
        end = min(pd.Timestamp(r.effective_to) if pd.notna(r.effective_to) else days[-1], days[-1])
        if end >= start:
            owner.loc[start:end] = int(r.pbs_id)
    owner = owner.dropna()
    return pd.DataFrame(
        {
            "pbs_id": owner.to_numpy(dtype=int),
            "entry_date": pd.DatetimeIndex(owner.index).astype("datetime64[ns]"),
            "feeders_expected": np.ones(len(owner), dtype=int),
        }
    )


def build_feeder_series(
    entries: pd.DataFrame,
    coverage: pd.DataFrame,
    cfg: DatasetConfig,
    feeder_id: int,
    d_from: date,
    d_to: date,
    day_starts: pd.DataFrame | None = None,
) -> DatasetResult:
    """GF-1: the hourly series of ONE feeder, the counterpart of `build_series` (same eligibility, DEM-1c, U-1, GATE-2 rules).

    An hour is expected only while the feeder has an effective PBS assignment (as known at the cutoff, `coverage`), and its slots
    come from the schedule of THAT PBS on that date; an entry counts only under the assignment's PBS. One feeder has no partial
    hour: COMPLETE or MISSING, and a missing hour is NaN, never zero. `feeder_aggregation` does not apply. The frame has the
    `build_series` columns plus `feeder_id`; `pbs_id` is the PBS the feeder was assigned to at that hour."""
    spec = validate_spec(cfg.target_spec)
    check_no_mixed_demand(spec)
    check_hour_convention(cfg.hour_convention or None)
    exp = feeder_coverage_days(coverage, feeder_id, d_from, d_to)
    slots = hour_slots(exp, day_starts, cfg.timezone)

    e = entries[
        (entries["feeder_id"] == feeder_id) & entries["status"].isin(cfg.eligible_statuses)
    ].copy()
    e["value"] = evaluate_spec(e, spec) if len(e) else pd.Series(dtype=float)
    e = e[e["value"].notna()]
    fh = feeder_hours(e, cfg.timezone) if len(e) else pd.DataFrame()
    if len(fh):
        g = fh[["pbs_id", "ts", "value"]].rename(columns={"value": "value_raw"})
    else:
        g = pd.DataFrame(
            {
                "pbs_id": pd.Series(dtype=int),
                "ts": pd.Series(dtype=f"datetime64[ns, {cfg.timezone}]"),
                "value_raw": pd.Series(dtype=float),
            }
        )
    out = slots.merge(g, how="left", on=["pbs_id", "ts"])
    # two operational dates of different PBS day starts can both claim an hour at a reassignment: keep the slot with a value
    out = (
        out.assign(_has=out["value_raw"].notna())
        .sort_values(["ts", "_has"], ascending=[True, False])
        .drop_duplicates("ts")
        .drop(columns="_has")
    )
    out["feeders_reporting"] = out["value_raw"].notna().astype(int)
    out["status"] = np.where(out["feeders_reporting"] == 1, STATUS_COMPLETE, STATUS_MISSING)
    out["value"] = out["value_raw"]
    out["value_usable"] = out["value"].notna()
    out["feeder_id"] = int(feeder_id)
    cols = [
        "feeder_id",
        "pbs_id",
        "ts",
        "entry_date",
        "entry_hour",
        "value",
        "value_raw",
        "feeders_expected",
        "feeders_reporting",
        "status",
        "value_usable",
    ]
    out = out.sort_values("ts").reset_index(drop=True)[cols]

    # coverage changes: a date whose PBS differs from the previous covered date, or that follows a gap
    owners = exp.sort_values("entry_date")
    moved = owners["pbs_id"].ne(owners["pbs_id"].shift()) & owners["pbs_id"].shift().notna()
    gap = owners["entry_date"].diff() > pd.Timedelta(days=1)
    changes = {int(feeder_id): [d.date() for d in owners.loc[moved | gap, "entry_date"]]}
    meta = {
        "config": json.loads(json.dumps(asdict(cfg), default=list)),
        "window": [str(d_from), str(d_to)],
        "subject": {"feeder_id": int(feeder_id)},
        "rows": int(len(out)),
        "dataset_hash": dataset_hash(out, cfg),
    }
    return DatasetResult(frame=out, coverage_changes=changes, meta=meta)


def dataset_hash(frame: pd.DataFrame, cfg: DatasetConfig) -> str:
    """Deterministic fingerprint of the dataset content + configuration (for training-run reproducibility)."""
    subject = (
        ["feeder_id"] if "feeder_id" in frame.columns else []
    )  # GF: a feeder series also hashes its feeder
    canon = frame[
        [*subject, "pbs_id", "ts", "value", "feeders_expected", "feeders_reporting", "status"]
    ].copy()
    canon["ts"] = canon["ts"].astype(str)
    canon["value"] = canon["value"].round(6)
    payload = json.dumps(asdict(cfg), sort_keys=True, default=list) + canon.to_csv(
        index=False, na_rep=""
    )
    return hashlib.sha256(payload.encode()).hexdigest()
