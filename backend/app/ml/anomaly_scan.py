"""Entry rows -> detector input -> flag candidates (PURE: no database, no framework).

The database part (reading rows, inserting flags) lives in app/features/anomalies/scan.py.

Decisions that matter:
* One series per (feeder, measure). Feeders are never summed: whether feeder values are independent
  contributions or repeated totals is an OPEN business question, and a per-feeder flag does not need it.
* Time axis = (entry_date, entry_hour) as a slot LABEL in the business timezone. The hour convention
  (hour-beginning vs hour-ending) is an OPEN decision and is deliberately not interpreted: the detector only
  needs evenly spaced slots, so every flag carries the label as typed.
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
    PERIOD_MINUTES,
    RULE_FLAT_RUN,
    Detection,
    DetectorParams,
    detect,
    flat_run_readings_needed,
)

SCAN_MEASURES = ("received_from_grid_mw", "local_generation_mw", "loadshed_mw", "demand_mw")


@dataclass(frozen=True)
class EntryRow:
    feeder_id: int
    pbs_id: int
    entry_date: date
    entry_hour: int
    values: Mapping[str, Decimal | float | None]


@dataclass(frozen=True)
class Flag:
    feeder_id: int
    pbs_id: int
    measure: str
    detection: Detection


def slot_timestamp(day: date, hour: int, tz: str) -> pd.Timestamp:
    """The slot label as a timezone-aware, on-the-hour timestamp."""
    if not 0 <= hour <= 23:
        raise ValueError(f"entry_hour out of range: {hour}")
    return pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=hour, tz=ZoneInfo(tz))


def scan_rows(
    rows: Iterable[EntryRow], params: DetectorParams, tz: str, report_from: datetime | None = None,
    measures: tuple[str, ...] = SCAN_MEASURES,
) -> list[Flag]:
    """Flags for every (feeder, measure) series, ordered by (feeder, measure, time).

    Rows before `report_from` are used only as baseline; only flags that occur at or after it are returned (a SPIKE at its
    slot, a FLAT_RUN at the slot where it reached the threshold).
    """
    reach = pd.Timedelta(minutes=PERIOD_MINUTES * (flat_run_readings_needed(params) - 1))
    by_feeder: dict[int, list[EntryRow]] = {}
    for row in rows:
        by_feeder.setdefault(row.feeder_id, []).append(row)
    since = None if report_from is None else pd.Timestamp(report_from)
    out: list[Flag] = []
    for feeder_id in sorted(by_feeder):
        feeder_rows = by_feeder[feeder_id]
        stamps = [slot_timestamp(r.entry_date, r.entry_hour, tz) for r in feeder_rows]
        pbs_at = dict(zip(stamps, (r.pbs_id for r in feeder_rows), strict=True))
        for measure in measures:
            pairs = [(ts, r.values.get(measure)) for ts, r in zip(stamps, feeder_rows, strict=True)]
            known = [(ts, float(v)) for ts, v in pairs if v is not None]
            if not known:
                continue
            series = pd.Series([v for _, v in known], index=pd.DatetimeIndex([ts for ts, _ in known]))
            first_slot = series.index.min()
            for det in detect(series, params):  # raises on duplicate slots: that would be a data-integrity fault
                if det.rule == RULE_FLAT_RUN and pd.Timestamp(det.ts_start) == first_slot:
                    continue  # left-censored: the run began before the data window
                occurred = pd.Timestamp(det.ts_start) + (reach if det.rule == RULE_FLAT_RUN else pd.Timedelta(0))
                if since is not None and occurred < since:
                    continue
                out.append(Flag(feeder_id, pbs_at[pd.Timestamp(det.ts_start)], measure, det))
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
        report_from=slot_timestamp(first_reported, 0, tz).to_pydatetime(),
    )
