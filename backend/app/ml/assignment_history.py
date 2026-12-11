"""C8: assignments as they were known at a past data cutoff. Pure pandas, no database.

Inputs
* revisions: every row of feeder_pbs_assignment_revisions with recorded_at <= as_of
  (assignment_id, revision_no, operation, feeder_id, pbs_id, effective_from, effective_to).
* current: assignments that exist now with created_at <= as_of (assignment_id, feeder_id, pbs_id, effective_from, effective_to).

For each assignment the latest revision at or before the cutoff is its state then; a DELETE means it did not exist.
An assignment with NO revision at or before the cutoff but created before it can only be read from its CURRENT values (its
history before the revision log began was never recorded). Those rows are returned too, and `exact` is False so the
dataset can say that the reconstruction is not guaranteed.
"""

import pandas as pd

COLUMNS = ["feeder_id", "pbs_id", "effective_from", "effective_to"]


def reconstruct_assignments(
    revisions: pd.DataFrame, current: pd.DataFrame
) -> tuple[pd.DataFrame, bool]:
    if revisions.empty:
        known = pd.DataFrame(columns=COLUMNS)
        seen: set[int] = set()
    else:
        latest = (
            revisions.sort_values(["assignment_id", "revision_no"])
            .groupby("assignment_id", as_index=False)
            .tail(1)
        )
        seen = {int(i) for i in latest["assignment_id"]}
        known = latest[latest["operation"] != "DELETE"][COLUMNS]
    legacy = (
        current[~current["assignment_id"].isin(seen)][COLUMNS]
        if not current.empty
        else pd.DataFrame(columns=COLUMNS)
    )
    frame = (
        pd.concat([known, legacy], ignore_index=True)
        if len(known) or len(legacy)
        else pd.DataFrame(columns=COLUMNS)
    )
    return frame.reset_index(drop=True), bool(legacy.empty)
