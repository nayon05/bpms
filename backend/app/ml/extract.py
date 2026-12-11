"""Database extraction for the dataset builder (SQL parameterized; no caller text is interpolated)."""

from collections.abc import Sequence
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.ml.assignment_history import reconstruct_assignments
from app.ml.dataset import DatasetConfig, DatasetResult, build_feeder_series, build_series
from app.ml.target import MEASURE_COLUMNS
from app.shared.eligibility_policy import exclusion_counts

# ---------------------------------------------------------------------------------------------------------
_ENTRY_COLS = [
    "entry_id",
    "assignment_id",
    "feeder_id",
    "pbs_id",
    "entry_date",
    "period_start_at",
    "period_end_at",
    *MEASURE_COLUMNS,
    "status",
    "recorded_at",
]


def extract_entries_asof(
    db: Session, pbs_ids: Sequence[int], d_from: date, d_to: date, as_of: datetime
) -> pd.DataFrame:
    """Latest revision of each entry recorded at or before `as_of` (status filtering happens AFTER, so an
    older eligible revision can never leak when the latest known revision is ineligible). Entries are identified by their
    operational date and period start (Task 9); the column keeps the name entry_date for the dataset builder."""
    stmt = text("""
SELECT DISTINCT ON (r.entry_id)
       r.entry_id, e.assignment_id, e.feeder_id, e.pbs_id, e.operational_date, e.period_start_at, e.period_end_at,
       r.received_from_grid_mw, r.local_generation_mw, r.loadshed_mw, r.demand_mw, r.loss_mw, r.status, r.recorded_at
FROM hourly_power_entry_revisions r
JOIN hourly_power_entries e ON e.id = r.entry_id
WHERE r.recorded_at <= :as_of AND e.operational_date >= :d_from AND e.operational_date <= :d_to AND e.pbs_id IN :pbs_ids
ORDER BY r.entry_id, r.revision_no DESC""").bindparams(bindparam("pbs_ids", expanding=True))
    rows = db.execute(
        stmt, {"as_of": as_of, "d_from": d_from, "d_to": d_to, "pbs_ids": list(pbs_ids)}
    ).all()
    df = pd.DataFrame(rows, columns=_ENTRY_COLS)
    for c in MEASURE_COLUMNS:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return df


def extract_coverage(
    db: Session, pbs_ids: Sequence[int], d_from: date, d_to: date, as_of: datetime
) -> tuple[pd.DataFrame, bool]:
    """Assignments as they were known at `as_of`, from the revision log (C8), restricted to the PBS and window.

    Returns (coverage, exact). exact is False when some assignment predates the revision log and had to be read from its
    current values (see app.ml.assignment_history)."""
    frame, exact = _assignments_asof(db, as_of)
    if frame.empty:
        return frame, exact
    keep = (
        frame["pbs_id"].isin(list(pbs_ids))
        & (frame["effective_from"] <= d_to)
        & (frame["effective_to"].isna() | (frame["effective_to"] >= d_from))
    )
    return frame[keep].reset_index(drop=True), exact


def _assignments_asof(db: Session, as_of: datetime) -> tuple[pd.DataFrame, bool]:
    revisions = pd.DataFrame(
        db.execute(
            text(
                "SELECT assignment_id, revision_no, operation, feeder_id, pbs_id, effective_from, effective_to "
                "FROM feeder_pbs_assignment_revisions WHERE recorded_at <= :as_of"
            ),
            {"as_of": as_of},
        ).all(),
        columns=[
            "assignment_id",
            "revision_no",
            "operation",
            "feeder_id",
            "pbs_id",
            "effective_from",
            "effective_to",
        ],
    )
    current = pd.DataFrame(
        db.execute(
            text(
                "SELECT a.id, a.feeder_id, a.pbs_id, a.effective_from, a.effective_to FROM feeder_pbs_assignments a "
                "WHERE a.created_at <= :as_of"
            ),
            {"as_of": as_of},
        ).all(),
        columns=["assignment_id", "feeder_id", "pbs_id", "effective_from", "effective_to"],
    )
    return reconstruct_assignments(revisions, current)


def extract_day_starts(db: Session, pbs_ids: Sequence[int]) -> pd.DataFrame:
    """The PBS operational schedule assignments with their day start (Task 10). Assignments change only from a future
    operational day (U-5) and only future ones can be cancelled, so the current rows describe every past date as it was."""
    stmt = text("""
SELECT a.pbs_id, a.effective_from, a.effective_to, v.day_start_minute
FROM pbs_operational_schedule_assignments a JOIN operational_schedule_versions v ON v.id = a.schedule_version_id
WHERE a.pbs_id IN :pbs_ids ORDER BY a.pbs_id, a.effective_from""").bindparams(
        bindparam("pbs_ids", expanding=True)
    )
    return pd.DataFrame(
        db.execute(stmt, {"pbs_ids": list(pbs_ids)}).all(),
        columns=["pbs_id", "effective_from", "effective_to", "day_start_minute"],
    )


def build_dataset(
    db: Session,
    cfg: DatasetConfig,
    pbs_ids: Sequence[int],
    d_from: date,
    d_to: date,
    as_of: datetime,
) -> DatasetResult:
    day_starts = extract_day_starts(db, pbs_ids)
    # a day start off the hour (e.g. 06:30) puts the second half of the last clock hour of d_to on operational date d_to + 1
    spill = bool(len(day_starts)) and bool((day_starts["day_start_minute"] % 60 != 0).any())
    entries = extract_entries_asof(
        db, pbs_ids, d_from, d_to + timedelta(days=1) if spill else d_to, as_of
    )
    coverage, history_exact = extract_coverage(db, pbs_ids, d_from, d_to, as_of)
    result = build_series(entries, coverage, cfg, d_from, d_to, day_starts)
    result.meta["non_standard_day_start"] = bool(len(day_starts)) and bool(
        (day_starts["day_start_minute"] != 0).any()
    )
    result.meta["as_of"] = as_of.isoformat()
    result.meta["entries_considered"] = int(len(entries))
    # D-02: how many extracted entries (latest revision as known at `as_of`) each NON-eligible status left out
    result.meta["excluded_by_status"] = exclusion_counts(
        entries["status"].tolist() if len(entries) else [], cfg.eligible_statuses
    )
    result.meta["assignment_history_exact"] = history_exact
    return result


# ------------------------------------------------------------------------------------------------------- GF: one feeder
def extract_feeder_entries_asof(
    db: Session, feeder_id: int, d_from: date, d_to: date, as_of: datetime
) -> pd.DataFrame:
    """`extract_entries_asof` for ONE feeder, under every PBS it was assigned to (latest revision known at `as_of`)."""
    stmt = text("""
SELECT DISTINCT ON (r.entry_id)
       r.entry_id, e.assignment_id, e.feeder_id, e.pbs_id, e.operational_date, e.period_start_at, e.period_end_at,
       r.received_from_grid_mw, r.local_generation_mw, r.loadshed_mw, r.demand_mw, r.loss_mw, r.status, r.recorded_at
FROM hourly_power_entry_revisions r
JOIN hourly_power_entries e ON e.id = r.entry_id
WHERE r.recorded_at <= :as_of AND e.operational_date >= :d_from AND e.operational_date <= :d_to AND e.feeder_id = :f
ORDER BY r.entry_id, r.revision_no DESC""")
    rows = db.execute(stmt, {"as_of": as_of, "d_from": d_from, "d_to": d_to, "f": feeder_id}).all()
    df = pd.DataFrame(rows, columns=_ENTRY_COLS)
    for c in MEASURE_COLUMNS:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return df


def extract_feeder_coverage(
    db: Session, feeder_id: int, d_from: date, d_to: date, as_of: datetime
) -> tuple[pd.DataFrame, bool]:
    """The feeder's assignments as known at `as_of` (C8) that touch the window."""
    frame, exact = _assignments_asof(db, as_of)
    if frame.empty:
        return frame, exact
    keep = (
        (frame["feeder_id"] == feeder_id)
        & (frame["effective_from"] <= d_to)
        & (frame["effective_to"].isna() | (frame["effective_to"] >= d_from))
    )
    return frame[keep].reset_index(drop=True), exact


def build_feeder_dataset(
    db: Session, cfg: DatasetConfig, feeder_id: int, d_from: date, d_to: date, as_of: datetime
) -> DatasetResult:
    """GF-1: `build_dataset` for one feeder (the schedules are those of the PBS it was assigned to)."""
    coverage, history_exact = extract_feeder_coverage(db, feeder_id, d_from, d_to, as_of)
    pbs_ids = sorted({int(x) for x in coverage["pbs_id"]}) if len(coverage) else []
    day_starts = extract_day_starts(db, pbs_ids) if pbs_ids else None
    spill = (
        day_starts is not None
        and bool(len(day_starts))
        and bool((day_starts["day_start_minute"] % 60 != 0).any())
    )
    entries = extract_feeder_entries_asof(
        db, feeder_id, d_from, d_to + timedelta(days=1) if spill else d_to, as_of
    )
    result = build_feeder_series(entries, coverage, cfg, feeder_id, d_from, d_to, day_starts)
    result.meta["non_standard_day_start"] = (
        day_starts is not None
        and bool(len(day_starts))
        and bool((day_starts["day_start_minute"] != 0).any())
    )
    result.meta["as_of"] = as_of.isoformat()
    result.meta["entries_considered"] = int(len(entries))
    result.meta["excluded_by_status"] = exclusion_counts(
        entries["status"].tolist() if len(entries) else [], cfg.eligible_statuses
    )
    result.meta["assignment_history_exact"] = history_exact
    return result
