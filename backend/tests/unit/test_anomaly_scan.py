from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from app.ml.anomaly import RULE_FLAT_RUN, RULE_SPIKE, DetectorParams
from app.ml.anomaly_scan import (
    SCAN_MEASURES,
    ZERO_RUN_EXEMPT_MEASURES,
    EntryRow,
    day_start,
    scan_rows,
    scan_window,
    slot_timestamp,
)
from app.shared.operational_time import period_from_legacy

TZ = "Asia/Dhaka"
DAY0 = date(2026, 1, 1)


def at(day: date, hour: int) -> pd.Timestamp:
    """The period start the database stores for (day, hour) (U-1, ck_entry_period_gate), in the business timezone."""
    return slot_timestamp(period_from_legacy(day, hour).start_at, TZ)


def rows_for(
    feeder: int,
    pbs: int,
    hours: int,
    measure: str = "received_from_grid_mw",
    *,
    seed: int = 1,
    start: date = DAY0,
    hour_offset: int = 0,
) -> list[EntryRow]:
    rng = np.random.default_rng(seed)
    out = []
    for i in range(hours):
        n = i + hour_offset
        day, hour = start + timedelta(days=n // 24), n % 24
        v = 50 + 10 * np.sin(2 * np.pi * hour / 24) + rng.normal(0, 0.5)
        out.append(
            EntryRow(
                feeder,
                pbs,
                at(day, hour).to_pydatetime(),
                {measure: Decimal(str(round(float(v), 3)))},
            )
        )
    return out


def with_value(
    rows: list[EntryRow], index: int, value: float, measure: str = "received_from_grid_mw"
):
    r = rows[index]
    rows[index] = EntryRow(
        r.feeder_id, r.pbs_id, r.period_start_at, {**r.values, measure: Decimal(str(value))}
    )
    return rows[index]


def test_slots_are_period_starts_in_the_business_timezone():
    ts = slot_timestamp(datetime(2026, 3, 1, 1, tzinfo=UTC), TZ)  # 07:00 Asia/Dhaka
    assert (ts.hour, ts.minute, str(ts.tz)) == (7, 0, TZ) and ts == at(date(2026, 3, 1), 7)
    assert day_start(date(2026, 3, 1), TZ) == at(date(2026, 3, 1), 0)
    with pytest.raises(ValueError):
        slot_timestamp(datetime(2026, 3, 1, 7), TZ)  # naive: no instant


def test_clean_data_yields_no_flags():
    assert scan_rows(rows_for(1, 10, 24 * 12), DetectorParams(), TZ) == []


def test_a_spike_is_attributed_to_its_feeder_pbs_and_measure():
    rows = rows_for(1, 10, 24 * 12)
    bad = with_value(rows, 24 * 10 + 3, 400.0)
    flags = scan_rows(rows, DetectorParams(), TZ)
    assert len(flags) == 1
    f = flags[0]
    assert (f.feeder_id, f.pbs_id, f.measure, f.detection.rule) == (
        1,
        10,
        "received_from_grid_mw",
        RULE_SPIKE,
    )
    assert f.detection.observed == 400.0
    assert f.detection.ts_start == slot_timestamp(bad.period_start_at, TZ).to_pydatetime()


def test_feeders_are_scanned_separately_never_summed():
    a, b = rows_for(1, 10, 24 * 12, seed=1), rows_for(2, 10, 24 * 12, seed=2)
    with_value(b, 24 * 10 + 5, 400.0)
    flags = scan_rows(a + b, DetectorParams(), TZ)
    assert [(f.feeder_id, f.detection.rule) for f in flags] == [(2, RULE_SPIKE)]


def test_each_measure_has_its_own_series():
    rows = rows_for(1, 10, 24 * 12, "loadshed_mw")
    with_value(rows, 24 * 10 + 2, 400.0, "loadshed_mw")
    flags = scan_rows(rows, DetectorParams(), TZ)
    assert [(f.measure, f.detection.rule) for f in flags] == [("loadshed_mw", RULE_SPIKE)]
    # decision 2026-12-10: demand_mw is no longer scanned, loss_mw is
    assert SCAN_MEASURES == (
        "received_from_grid_mw",
        "local_generation_mw",
        "loadshed_mw",
        "loss_mw",
    )


def test_pbs_follows_the_entry_at_that_slot_not_the_current_assignment():
    rows = rows_for(1, 10, 24 * 12)
    for i in range(24 * 9, len(rows)):  # the feeder moved to PBS 20 on day 10
        r = rows[i]
        rows[i] = EntryRow(r.feeder_id, 20, r.period_start_at, r.values)
    with_value(rows, 24 * 4 + 1, 400.0)  # before the move
    with_value(rows, 24 * 10 + 1, 400.0)  # after the move
    flags = scan_rows(rows, DetectorParams(), TZ)
    assert sorted((f.detection.observed, f.pbs_id) for f in flags) == [(400.0, 10), (400.0, 20)]


def test_report_from_hides_older_flags_but_keeps_them_as_baseline():
    rows = rows_for(1, 10, 24 * 14)
    old = with_value(rows, 24 * 9 + 3, 400.0)
    new = with_value(rows, 24 * 13 + 3, 400.0)
    everything = scan_rows(rows, DetectorParams(), TZ)
    assert len(everything) == 2
    cutoff = at(date(2026, 1, 12), 0).to_pydatetime()
    recent = scan_rows(rows, DetectorParams(), TZ, report_from=cutoff)
    assert [f.detection.ts_start for f in recent] == [
        slot_timestamp(new.period_start_at, TZ).to_pydatetime()
    ]
    assert old.period_start_at < at(date(2026, 1, 12), 0)


def test_a_flat_run_starting_inside_the_window_is_reported_once_with_its_pbs():
    rows = rows_for(1, 10, 24 * 12)
    for i in range(24 * 6, 24 * 6 + 30):
        with_value(rows, i, 42.0)
    runs = [f for f in scan_rows(rows, DetectorParams(), TZ) if f.detection.rule == RULE_FLAT_RUN]
    assert len(runs) == 1 and runs[0].detection.score == 30.0 and runs[0].pbs_id == 10


def test_a_flat_run_that_begins_before_the_window_is_left_censored_and_not_reported():
    rows = rows_for(1, 10, 24 * 12)
    for i in range(0, 40):  # constant from the very first slot of the data
        with_value(rows, i, 42.0)
    assert [
        f for f in scan_rows(rows, DetectorParams(), TZ) if f.detection.rule == RULE_FLAT_RUN
    ] == []


def test_missing_values_are_gaps_not_zeros_and_empty_input_is_fine():
    rows = rows_for(1, 10, 24 * 12)
    rows = [
        r for i, r in enumerate(rows) if not (24 * 10 <= i < 24 * 10 + 6)
    ]  # six hours not entered
    assert scan_rows(rows, DetectorParams(), TZ) == []
    assert scan_rows([], DetectorParams(), TZ) == []
    no_values = [EntryRow(1, 10, at(DAY0, h).to_pydatetime(), {}) for h in range(24)]
    assert scan_rows(no_values, DetectorParams(), TZ) == []


def test_none_values_are_skipped_not_treated_as_zero():
    rows = rows_for(1, 10, 24 * 12)
    r = rows[24 * 10 + 2]
    rows[24 * 10 + 2] = EntryRow(
        r.feeder_id, r.pbs_id, r.period_start_at, {"received_from_grid_mw": None}
    )
    assert scan_rows(rows, DetectorParams(), TZ) == []


def test_ordering_is_by_feeder_then_measure_then_time_and_input_order_does_not_matter():
    a, b = rows_for(1, 10, 24 * 12, seed=1), rows_for(2, 10, 24 * 12, seed=2)
    with_value(a, 24 * 10 + 1, 400.0)
    with_value(b, 24 * 9 + 1, 400.0)
    forward = scan_rows(a + b, DetectorParams(), TZ)
    reverse = scan_rows((a + b)[::-1], DetectorParams(), TZ)
    assert [(f.feeder_id) for f in forward] == [1, 2] and forward == reverse


def test_scan_window_reports_the_lookback_days_and_reads_the_baseline_before_them():
    w = scan_window(date(2026, 11, 4), 3, 7, TZ)
    assert w.fetch_to == date(2026, 11, 4)
    assert w.fetch_from == date(2026, 10, 26)  # first reported day 2 Nov minus 7 days
    assert w.report_from == at(date(2026, 11, 2), 0).to_pydatetime()
    one = scan_window(date(2026, 11, 4), 1, 7, TZ)
    assert one.report_from == at(date(2026, 11, 4), 0).to_pydatetime()
    for bad in ((0, 7), (3, 0)):
        with pytest.raises(ValueError):
            scan_window(date(2026, 11, 4), *bad, TZ)


# ---- U-8: a flat run is reported when it REACHES the threshold inside the report window ------------------------------
def _run_rows(start_index: int, length: int) -> list[EntryRow]:
    rows = rows_for(1, 10, 24 * 12)
    for i in range(start_index, start_index + length):
        with_value(rows, i, 42.0)
    return rows


def _reported(rows: list[EntryRow], minutes: int, report_index: int) -> list:
    since = at(DAY0, 0) + timedelta(hours=report_index)
    return [
        f
        for f in scan_rows(
            rows, DetectorParams(flat_run_minutes=minutes), TZ, since.to_pydatetime()
        )
        if f.detection.rule == RULE_FLAT_RUN
    ]


def test_a_run_that_starts_before_the_report_window_but_reaches_the_threshold_inside_it_is_reported():
    rows = _run_rows(24 * 2, 24 * 5)  # 5 days flat, starting on day 2
    assert (
        len(_reported(rows, 4 * 24 * 60, 24 * 8)) == 0
    )  # reached the 4-day threshold on day 5: before the window
    found = _reported(
        rows, 4 * 24 * 60, 24 * 5
    )  # window opens at the reaching slot (day 2 + 95 h = 2+3d23h)
    assert len(found) == 1 and found[0].detection.ts_start == at(DAY0, 0) + timedelta(days=2)


def test_the_reaching_slot_is_the_boundary_exactly():
    rows = _run_rows(24 * 2, 24 * 5)
    reach = 24 * 2 + 4 * 24 - 1  # index of the 96th identical reading
    assert len(_reported(rows, 4 * 24 * 60, reach)) == 1
    assert _reported(rows, 4 * 24 * 60, reach + 1) == []


def test_a_spike_is_still_reported_by_its_own_slot():
    rows = rows_for(1, 10, 24 * 12)
    with_value(rows, 24 * 10, 500.0)
    since = at(DAY0, 0) + timedelta(hours=24 * 10)
    spikes = [
        f
        for f in scan_rows(rows, DetectorParams(), TZ, since.to_pydatetime())
        if f.detection.rule == RULE_SPIKE
    ]
    assert len(spikes) == 1
    later = since + timedelta(hours=1)
    assert [
        f
        for f in scan_rows(rows, DetectorParams(), TZ, later.to_pydatetime())
        if f.detection.rule == RULE_SPIKE
    ] == []


# ---- Task 10 (GATE-1): a feeder whose grid changes gets one series per period length ------------------------------------------
def test_a_grid_change_splits_the_feeder_series_and_each_part_uses_its_own_period_length() -> None:
    hourly = rows_for(1, 10, 24 * 10)  # 10 days on 60 minutes
    switch = at(DAY0 + timedelta(days=10), 0)
    half = []
    for i in range(48 * 10):  # then 10 days on 30 minutes
        ts = (switch + pd.Timedelta(minutes=30 * i)).to_pydatetime()
        v = 50 + 10 * np.sin(2 * np.pi * (i / 2) / 24)
        half.append(
            EntryRow(1, 10, ts, {"received_from_grid_mw": Decimal(str(round(float(v), 3)))}, 30)
        )
    half[48 * 9 + 5] = EntryRow(
        1, 10, half[48 * 9 + 5].period_start_at, {"received_from_grid_mw": Decimal("999")}, 30
    )
    for k in range(200, 205):  # 5 x 30 min = 150 min unchanged
        half[k] = EntryRow(
            1, 10, half[k].period_start_at, {"received_from_grid_mw": Decimal("7")}, 30
        )
    flags = scan_rows(hourly + half, DetectorParams(flat_run_minutes=120), TZ)
    spikes = [f for f in flags if f.detection.rule == RULE_SPIKE]
    # the injected value is compared with the same 30-minute slot of earlier days (the flat stretch is also unusual there)
    assert half[48 * 9 + 5].period_start_at in [f.detection.ts_start for f in spikes]
    assert all(f.detection.ts_start >= switch for f in spikes)  # the hourly part has no anomaly
    runs = [f for f in flags if f.detection.rule == RULE_FLAT_RUN]
    assert (
        len(runs) == 1
        and runs[0].detection.detail["elapsed_minutes"] == 150
        and runs[0].detection.detail["period_minutes"] == 30
    )


# ---- zero runs of load shed and loss are "none", not a stuck reading (decision 2026-12-10) ----------------------------
def _with_run(measure: str, value: float, start: int = 24 * 10, length: int = 30) -> list[EntryRow]:
    rows = rows_for(1, 10, 24 * 12, measure)
    for i in range(start, start + length):
        with_value(rows, i, value, measure)
    return rows


def _flat_runs(rows: list[EntryRow]) -> list[tuple[str, float]]:
    return [
        (f.measure, f.detection.observed)
        for f in scan_rows(rows, DetectorParams(), TZ)
        if f.detection.rule == RULE_FLAT_RUN
    ]


def test_a_zero_loss_run_is_not_a_flat_run():
    assert _flat_runs(_with_run("loss_mw", 0.0)) == []


def test_a_zero_load_shed_run_is_not_a_flat_run():
    assert _flat_runs(_with_run("loadshed_mw", 0.0)) == []


def test_a_non_zero_loss_run_is_still_flagged():
    assert _flat_runs(_with_run("loss_mw", 3.5)) == [("loss_mw", 3.5)]


def test_a_non_zero_load_shed_run_is_still_flagged():
    assert _flat_runs(_with_run("loadshed_mw", 12.0)) == [("loadshed_mw", 12.0)]


def test_other_measures_still_flag_a_zero_run():
    assert ZERO_RUN_EXEMPT_MEASURES == {"loadshed_mw", "loss_mw"}
    for measure in ("received_from_grid_mw", "local_generation_mw"):
        assert _flat_runs(_with_run(measure, 0.0)) == [(measure, 0.0)]
        assert _flat_runs(_with_run(measure, 42.0)) == [(measure, 42.0)]


def test_an_entirely_zero_load_shed_and_loss_history_is_quiet():
    rows = [
        EntryRow(
            1,
            10,
            at(DAY0 + timedelta(days=i // 24), i % 24).to_pydatetime(),
            {"loadshed_mw": Decimal("0"), "loss_mw": Decimal("0")},
        )
        for i in range(24 * 12)
    ]
    assert scan_rows(rows, DetectorParams(), TZ) == []
