"""Database extraction for the dataset builder (SQL parameterized; no caller text is interpolated)."""
from datetime import date, datetime
from typing import Sequence

import pandas as pd
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from app.ml.assignment_history import reconstruct_assignments
from app.shared.eligibility_policy import exclusion_counts
from app.ml.dataset import DatasetConfig, DatasetResult, build_series
from app.ml.target import MEASURE_COLUMNS

# ---------------------------------------------------------------------------------------------------------
_ENTRY_COLS = ["entry_id", "assignment_id", "feeder_id", "pbs_id", "entry_date", "entry_hour",
               *MEASURE_COLUMNS, "status", "recorded_at"]


def extract_entries_asof(db: Session, pbs_ids: Sequence[int], d_from: date, d_to: date,
                         as_of: datetime) -> pd.DataFrame:
    """Latest revision of each entry recorded at or before `as_of` (status filtering happens AFTER, so an
    older eligible revision can never leak when the latest known revision is ineligible)."""
    stmt = text("""
SELECT DISTINCT ON (r.entry_id)
       r.entry_id, e.assignment_id, e.feeder_id, e.pbs_id, e.entry_date, e.entry_hour,
       r.received_from_grid_mw, r.local_generation_mw, r.loadshed_mw, r.demand_mw, r.loss_mw, r.status, r.recorded_at
FROM hourly_power_entry_revisions r
JOIN hourly_power_entries e ON e.id = r.entry_id
WHERE r.recorded_at <= :as_of AND e.entry_date >= :d_from AND e.entry_date <= :d_to AND e.pbs_id IN :pbs_ids
ORDER BY r.entry_id, r.revision_no DESC""").bindparams(bindparam("pbs_ids", expanding=True))
    rows = db.execute(stmt, {"as_of": as_of, "d_from": d_from, "d_to": d_to, "pbs_ids": list(pbs_ids)}).all()
    df = pd.DataFrame(rows, columns=_ENTRY_COLS)
    for c in MEASURE_COLUMNS:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return df


def extract_coverage(db: Session, pbs_ids: Sequence[int], d_from: date, d_to: date,
                     as_of: datetime) -> tuple[pd.DataFrame, bool]:
    """Assignments as they were known at `as_of`, from the revision log (C8), restricted to the PBS and window.

    Returns (coverage, exact). exact is False when some assignment predates the revision log and had to be read from its
    current values (see app.ml.assignment_history)."""
    revisions = pd.DataFrame(db.execute(text(
        "SELECT assignment_id, revision_no, operation, feeder_id, pbs_id, effective_from, effective_to "
        "FROM feeder_pbs_assignment_revisions WHERE recorded_at <= :as_of"), {"as_of": as_of}).all(),
        columns=["assignment_id", "revision_no", "operation", "feeder_id", "pbs_id", "effective_from", "effective_to"])
    current = pd.DataFrame(db.execute(text(
        "SELECT a.id, a.feeder_id, a.pbs_id, a.effective_from, a.effective_to FROM feeder_pbs_assignments a "
        "WHERE a.created_at <= :as_of"), {"as_of": as_of}).all(),
        columns=["assignment_id", "feeder_id", "pbs_id", "effective_from", "effective_to"])
    frame, exact = reconstruct_assignments(revisions, current)
    if frame.empty:
        return frame, exact
    keep = (frame["pbs_id"].isin(list(pbs_ids)) & (frame["effective_from"] <= d_to)
            & (frame["effective_to"].isna() | (frame["effective_to"] >= d_from)))
    return frame[keep].reset_index(drop=True), exact


def build_dataset(db: Session, cfg: DatasetConfig, pbs_ids: Sequence[int], d_from: date, d_to: date,
                  as_of: datetime) -> DatasetResult:
    entries = extract_entries_asof(db, pbs_ids, d_from, d_to, as_of)
    coverage, history_exact = extract_coverage(db, pbs_ids, d_from, d_to, as_of)
    result = build_series(entries, coverage, cfg, d_from, d_to)
    result.meta["as_of"] = as_of.isoformat()
    result.meta["entries_considered"] = int(len(entries))
    # D-02: how many extracted entries (latest revision as known at `as_of`) each NON-eligible status left out
    result.meta["excluded_by_status"] = exclusion_counts(entries["status"].tolist() if len(entries) else [],
                                                         cfg.eligible_statuses)
    result.meta["assignment_history_exact"] = history_exact
    return result
