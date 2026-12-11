"""Entry rows -> detector input -> flag candidates (PURE: no database, no framework).

The database part (reading rows, inserting flags) lives in app/features/anomalies/scan.py.

Decisions that matter:
* One series per (feeder, measure). Feeders are never summed: whether feeder values are independent
  contributions or repeated totals is an OPEN business question, and a per-feeder flag does not need it.
* Time axis (Task 9) = the entry's own `period_start_at` (NOT NULL since migration 0035), shown in the business timezone. Entry
  hours are hour-beginning (U-1), so a flag's ts_start is the start instant of the flagged period.
* Task 10 (GATE-1): one series per (feeder, measure, period length). A feeder whose grid changed (for example 60 -> 30 minutes)
  gets one series per length: a SPIKE is compared only with the same slot of earlier days on the same grid, and a FLAT_RUN never
  joins readings of two grids. Elapsed time is counted with the series' own period length (U-8).
* A flag's PBS is the PBS the entry was attributed to at that slot (entries carry it), never the feeder's
  current PBS, so a later reassignment does not rewrite history.
* A FLAT_RUN that starts at the first slot of the data window is left-censored (its real start is unknown and
  would change with every scan), so it is not reported; it is flagged once it starts inside a window.
* U-8: a FLAT_RUN is reported when the slot at which it REACHED the threshold is inside the report window (a SPIKE when
  its own slot is). Reporting by start would make any threshold longer than the lookback undetectable. The run must still
  start inside the fetched data (baseline days + lookback), and the flag's identity is its start, so it is stored once.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd

from app.ml.anomaly import (
    RULE_FLAT_RUN,
    Detection,
    DetectorParams,
    detect,
    flat_run_readings_needed,
)
from app.shared.operational_time import local_day_start_utc

# Decision 2026-12-10 (DEM-1 follow-up): demand_mw is not scanned (derived demand repeats its four components); loss_mw is scanned
# on its own. For load shed and loss, 0 is the normal state ("none"), so a run of exactly 0 is never a repeated-value flag.
SCAN_MEASURES = ("received_from_grid_mw", "local_generation_mw", "loadshed_mw", "loss_mw")
ZERO_RUN_EXEMPT_MEASURES = frozenset({"loadshed_mw", "loss_mw"})


@dataclass(frozen=True)
class EntryRow:
    feeder_id: int
    pbs_id: int
    period_start_at: datetime  # aware; the period's start instant
    values: Mapping[str, Decimal | float | None]
    period_minutes: int = 60  # the period's length (period_end_at - period_start_at)


@dataclass(frozen=True)
class Flag:
    feeder_id: int
    pbs_id: int
    measure: str
    detection: Detection


def slot_timestamp(instant: datetime, tz: str) -> pd.Timestamp:
    """A period start as a timestamp in the business timezone; a naive value is refused (it has no instant)."""
    if instant.tzinfo is None:
        raise ValueError("period_start_at must be timezone-aware")
    return pd.Timestamp(instant).tz_convert(ZoneInfo(tz))


def day_start(day: date, tz: str) -> pd.Timestamp:
    """The instant the business date starts (00:00 local), from the operational-time engine."""
    return pd.Timestamp(local_day_start_utc(day, tz)).tz_convert(ZoneInfo(tz))


def scan_rows(
    rows: Iterable[EntryRow],
    params: DetectorParams,
    tz: str,
    report_from: datetime | None = None,
    measures: tuple[str, ...] = SCAN_MEASURES,
) -> list[Flag]:
    """Flags for every (feeder, measure) series, ordered by (feeder, measure, time).

    Rows before `report_from` are used only as baseline; only flags that occur at or after it are returned (a SPIKE at its
    slot, a FLAT_RUN at the slot where it reached the threshold).
    """
    by_feeder: dict[int, list[EntryRow]] = {}
    for row in rows:
        by_feeder.setdefault(row.feeder_id, []).append(row)
    since = None if report_from is None else pd.Timestamp(report_from)
    out: list[Flag] = []
    for feeder_id in sorted(by_feeder):
        all_rows = by_feeder[feeder_id]
        found: list[Flag] = []
        for minutes in sorted({r.period_minutes for r in all_rows}):
            feeder_rows = [r for r in all_rows if r.period_minutes == minutes]
            reach = pd.Timedelta(minutes=minutes * (flat_run_readings_needed(params, minutes) - 1))
            stamps = [slot_timestamp(r.period_start_at, tz) for r in feeder_rows]
            pbs_at = dict(zip(stamps, (r.pbs_id for r in feeder_rows), strict=True))
            for measure in measures:
                pairs = [
                    (ts, r.values.get(measure)) for ts, r in zip(stamps, feeder_rows, strict=True)
                ]
                known = [(ts, float(v)) for ts, v in pairs if v is not None]
                if not known:
                    continue
                series = pd.Series(
                    [v for _, v in known], index=pd.DatetimeIndex([ts for ts, _ in known])
                )
                first_slot = series.index.min()
                # raises on duplicate slots: a data-integrity fault
                for det in detect(
                    series, params, minutes, skip_zero_runs=measure in ZERO_RUN_EXEMPT_MEASURES
                ):
                    if det.rule == RULE_FLAT_RUN and pd.Timestamp(det.ts_start) == first_slot:
                        continue  # left-censored: the run began before this series' data
                    occurred = pd.Timestamp(det.ts_start) + (
                        reach if det.rule == RULE_FLAT_RUN else pd.Timedelta(0)
                    )
                    if since is not None and occurred < since:
                        continue
                    found.append(Flag(feeder_id, pbs_at[pd.Timestamp(det.ts_start)], measure, det))
        out.extend(sorted(found, key=lambda f: (f.measure, f.detection.ts_start, f.detection.rule)))
    return out


@dataclass(frozen=True)
class ScanWindow:
    fetch_from: date  # first entry date to read (baseline for the first reported day)
    fetch_to: date  # last entry date to read (today, business timezone)
    report_from: datetime  # only flags starting at or after this slot are reported


def scan_window(today: date, lookback_days: int, baseline_days: int, tz: str) -> ScanWindow:
    """Report the last `lookback_days` business days (today included); read `baseline_days` more before them."""
    if lookback_days < 1 or baseline_days < 1:
        raise ValueError("lookback_days and baseline_days must be >= 1")
    first_reported = today - timedelta(days=lookback_days - 1)
    return ScanWindow(
        fetch_from=first_reported - timedelta(days=baseline_days),
        fetch_to=today,
        report_from=day_start(first_reported, tz).to_pydatetime(),
    )
