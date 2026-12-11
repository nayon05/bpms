"""Task 9 grep guard: which application files may still name the legacy hour label `entry_hour`.

The canonical identity of an entry is its period (`period_start_at`, NOT NULL since migration 0035). The allowlist may only
SHRINK: a new consumer must read the period, not re-derive time from (entry_date, entry_hour). Removing a file from the list once
it no longer uses the label is expected; adding one is a deliberate decision recorded here with its reason.
"""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"

ALLOWED = {
    # the legacy key itself and its write path (kept until the gate relaxation, Task 10): model, constraint message, entry API
    "core/db_errors.py",
    "features/data_entry/models.py",
    "features/data_entry/periods.py",
    "features/data_entry/schemas.py",
    "features/data_entry/service.py",
    # reports: the API field `entry_hour` of HourlyRow is the Asia/Dhaka CLOCK hour of the period start (Task 10 stage 10d);
    # the stored column is never read by reports (they read period_start_at/period_end_at)
    "features/reports/export.py",
    "features/reports/repository.py",
    "features/reports/schemas.py",
    "features/reports/service.py",
    # output column names of the dataset (period number - 1) and the documented meaning of the vocabulary
    "ml/dataset.py",
    "ml/target.py",
    # the pure engine's legacy converter (period_from_legacy)
    "shared/operational_time.py",
}
NEVER = {
    "ml/extract.py",
    "ml/anomaly_scan.py",
    "features/anomalies/scan.py",
    "features/forecasting/scoring.py",
    "features/forecasting/forecast_service.py",
    "ml/features.py",
    "features/data_entry/repository.py",  # Task 10 stage 10c: entries are found by (assignment_id, period_start_at)
    "features/reports/tou_logic.py",
}  # Task 10 stage 10d: TOU classifies clock hours, not entry labels


def _users() -> set[str]:
    word = re.compile(r"\bentry_hour\b")
    return {
        p.relative_to(APP).as_posix()
        for p in APP.rglob("*.py")
        if "__pycache__" not in p.parts and word.search(p.read_text(encoding="utf-8"))
    }


def test_entry_hour_is_named_only_by_the_allowlisted_files() -> None:
    extra = _users() - ALLOWED
    assert not extra, (
        f"new use of the legacy hour label (read period_start_at instead): {sorted(extra)}"
    )


def test_the_consumers_moved_in_task_9_stay_on_the_period() -> None:
    assert not (_users() & NEVER)
    assert not (ALLOWED & NEVER)


def test_the_allowlist_has_no_stale_entries() -> None:
    stale = ALLOWED - _users()
    assert not stale, f"remove these from ALLOWED, they no longer use entry_hour: {sorted(stale)}"
