from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.ml.dataset import (
    DatasetConfig,
    build_series,
    dataset_hash,
    evaluate_spec,
    expected_feeders,
    feeder_hours,
    hour_slots,
)
from app.ml.quality import summarize
from app.ml.target import SpecError
from app.shared.operational_time import period_from_legacy

D = date
SPEC = {"type": "COLUMN", "column": "received_from_grid_mw"}
LIN = {
    "type": "LINEAR",
    "terms": [
        {"column": "received_from_grid_mw", "coefficient": 1},
        {"column": "local_generation_mw", "coefficient": 1},
    ],
}
ELIGIBLE = ("APPROVED", "CORRECTED", "LOCKED")


def cfg(**kw):  # type: ignore[no-untyped-def]
    base = dict(
        target_spec=SPEC,
        feeder_aggregation="SUM",
        eligible_statuses=ELIGIBLE,
        hour_convention="HOUR_BEGINNING",
    )
    base.update(kw)
    return DatasetConfig(**base)


def entries(rows):  # type: ignore[no-untyped-def]
    cols = [
        "entry_id",
        "assignment_id",
        "feeder_id",
        "pbs_id",
        "entry_date",
        "entry_hour",
        "received_from_grid_mw",
        "local_generation_mw",
        "loadshed_mw",
        "demand_mw",
        "status",
        "recorded_at",
    ]
    out = []
    for i, r in enumerate(rows):
        feeder, day, hour, recv, status = r[:5]
        local = r[5] if len(r) > 5 else None
        out.append(
            [i, feeder, feeder, 1, day, hour, recv, local, None, None, status, datetime(2026, 1, 1)]
        )
    df = pd.DataFrame(out, columns=cols)
    # what the database stores (ck_entry_period_gate, U-1): the period of (date, hour), from the engine
    df["period_start_at"] = [
        period_from_legacy(d, int(h)).start_at
        for d, h in zip(df["entry_date"], df["entry_hour"], strict=True)
    ]
    df["period_end_at"] = [t + timedelta(hours=1) for t in df["period_start_at"]]
    return df


def coverage(rows):  # type: ignore[no-untyped-def]
    return pd.DataFrame(rows, columns=["feeder_id", "pbs_id", "effective_from", "effective_to"])


TWO_FEEDERS = coverage([(10, 1, D(2025, 12, 1), None), (11, 1, D(2025, 12, 1), None)])


def slot(res, day, hour):  # type: ignore[no-untyped-def]
    f = res.frame
    return f[(f.entry_date == pd.Timestamp(day)) & (f.entry_hour == hour)].iloc[0]


def test_sum_complete_partial_missing_and_policy() -> None:
    e = entries(
        [
            (10, D(2026, 1, 1), 0, 5.0, "APPROVED"),
            (11, D(2026, 1, 1), 0, 3.0, "APPROVED"),
            (10, D(2026, 1, 1), 1, 4.0, "APPROVED"),
        ]
    )
    res = build_series(e, TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 2))
    assert len(res.frame) == 48  # 2 days x 24 expected slots, none invented
    h0, h1, h2 = (
        slot(res, D(2026, 1, 1), 0),
        slot(res, D(2026, 1, 1), 1),
        slot(res, D(2026, 1, 1), 2),
    )
    assert (h0.value, h0.status, h0.feeders_reporting) == (8.0, "COMPLETE", 2)
    assert (
        h1.status == "PARTIAL"
        and np.isnan(h1.value)
        and h1.value_raw == 4.0
        and not h1.value_usable
    )
    assert h2.status == "MISSING" and np.isnan(h2.value)  # gaps are recorded, never filled
    kept = build_series(e, TWO_FEEDERS, cfg(partial_policy="keep"), D(2026, 1, 1), D(2026, 1, 2))
    assert (
        slot(kept, D(2026, 1, 1), 1).value == 4.0
        and slot(kept, D(2026, 1, 1), 1).status == "PARTIAL"
    )


def test_mean_and_max_keep_partial_values() -> None:
    e = entries([(10, D(2026, 1, 1), 0, 6.0, "APPROVED")])  # one feeder of two reports
    for agg in ("MEAN", "MAX"):
        res = build_series(
            e, TWO_FEEDERS, cfg(feeder_aggregation=agg), D(2026, 1, 1), D(2026, 1, 1)
        )
        s = slot(res, D(2026, 1, 1), 0)
        assert s.value == 6.0 and s.status == "PARTIAL"  # usable (repeated totals) but flagged
    e2 = entries([(10, D(2026, 1, 1), 0, 6.0, "APPROVED"), (11, D(2026, 1, 1), 0, 8.0, "APPROVED")])
    assert (
        slot(
            build_series(
                e2, TWO_FEEDERS, cfg(feeder_aggregation="MEAN"), D(2026, 1, 1), D(2026, 1, 1)
            ),
            D(2026, 1, 1),
            0,
        ).value
        == 7.0
    )
    assert (
        slot(
            build_series(
                e2, TWO_FEEDERS, cfg(feeder_aggregation="MAX"), D(2026, 1, 1), D(2026, 1, 1)
            ),
            D(2026, 1, 1),
            0,
        ).value
        == 8.0
    )


def test_ineligible_status_and_missing_inputs_do_not_count() -> None:
    e = entries([(10, D(2026, 1, 1), 0, 5.0, "APPROVED"), (11, D(2026, 1, 1), 0, 3.0, "DRAFT")])
    s = slot(build_series(e, TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 1)), D(2026, 1, 1), 0)
    assert s.feeders_reporting == 1 and s.status == "PARTIAL"
    # LINEAR target: a feeder missing one needed input is NOT reporting (never treated as zero)
    e = entries(
        [
            (10, D(2026, 1, 1), 0, 5.0, "APPROVED", 2.0),
            (11, D(2026, 1, 1), 0, 3.0, "APPROVED", None),
        ]
    )
    res = build_series(
        e, TWO_FEEDERS, cfg(target_spec=LIN, feeder_aggregation="MAX"), D(2026, 1, 1), D(2026, 1, 1)
    )
    s = slot(res, D(2026, 1, 1), 0)
    assert s.feeders_reporting == 1 and s.value == 7.0


def test_over_reported_when_entries_exceed_known_coverage() -> None:
    cov = coverage([(10, 1, D(2025, 12, 1), None)])
    e = entries([(10, D(2026, 1, 1), 0, 5.0, "APPROVED"), (11, D(2026, 1, 1), 0, 3.0, "APPROVED")])
    assert (
        slot(build_series(e, cov, cfg(), D(2026, 1, 1), D(2026, 1, 1)), D(2026, 1, 1), 0).status
        == "OVER_REPORTED"
    )


def test_expected_feeders_follow_assignment_coverage_and_changes_are_flagged() -> None:
    cov = coverage(
        [
            (10, 1, D(2025, 12, 1), None),
            (11, 1, D(2026, 1, 3), D(2026, 1, 4)),
            (12, 2, D(2026, 1, 2), None),
        ]
    )
    exp = expected_feeders(cov, D(2026, 1, 1), D(2026, 1, 5))
    per = {(r.pbs_id, r.entry_date.date()): r.feeders_expected for r in exp.itertuples()}
    assert (
        per[(1, D(2026, 1, 2))] == 1
        and per[(1, D(2026, 1, 3))] == 2
        and per[(1, D(2026, 1, 5))] == 1
    )
    assert (2, D(2026, 1, 1)) not in per  # no coverage -> no slots at all
    res = build_series(entries([]), cov, cfg(), D(2026, 1, 1), D(2026, 1, 5))
    assert res.coverage_changes[1] == [D(2026, 1, 3), D(2026, 1, 5)]
    assert res.coverage_changes[2] == []
    assert set(res.frame.status) == {"MISSING"}  # empty input must not crash or invent data


def test_slots_are_the_engine_periods_hour_beginning_in_dhaka() -> None:
    """Golden: the slot of (date, hour) is the period [date hour:00, hour+1:00) Asia/Dhaka, the same instant the old
    hour-beginning computation gave (date + hour, localized)."""
    days = pd.Series(pd.to_datetime([D(2026, 1, 1), D(2026, 1, 2)]))
    s = hour_slots(pd.DataFrame({"pbs_id": [1, 1], "entry_date": days}), None, "Asia/Dhaka")
    assert len(s) == 48 and list(s.entry_hour[:24]) == list(range(24))
    legacy = (s.entry_date + pd.to_timedelta(s.entry_hour, unit="h")).dt.tz_localize("Asia/Dhaka")
    assert (s.ts == legacy).all()
    assert (
        str(s.ts.iloc[0]) == "2026-01-01 00:00:00+06:00"
        and str(s.ts.iloc[47]) == "2026-01-02 23:00:00+06:00"
    )


def test_values_are_placed_by_the_entry_period_and_hour_ending_is_refused() -> None:
    e = entries([(10, D(2026, 1, 1), 5, 7.0, "APPROVED")])
    one = coverage([(10, 1, D(2025, 12, 1), None)])
    res = build_series(e, one, cfg(), D(2026, 1, 1), D(2026, 1, 1))
    assert slot(res, D(2026, 1, 1), 5).value == 7.0
    # the stored period wins over the label: a period one hour later lands in the next slot
    moved = e.assign(
        period_start_at=[period_from_legacy(D(2026, 1, 1), 6).start_at],
        period_end_at=[period_from_legacy(D(2026, 1, 1), 6).end_at],
    )
    res2 = build_series(moved, one, cfg(), D(2026, 1, 1), D(2026, 1, 1))
    assert pd.isna(slot(res2, D(2026, 1, 1), 5).value) and slot(res2, D(2026, 1, 1), 6).value == 7.0
    with pytest.raises(SpecError, match="U-1"):
        build_series(e, one, cfg(hour_convention="HOUR_ENDING"), D(2026, 1, 1), D(2026, 1, 1))


def test_hash_is_deterministic_order_independent_and_sensitive() -> None:
    rows = [
        (10, D(2026, 1, 1), 0, 5.0, "APPROVED"),
        (11, D(2026, 1, 1), 0, 3.0, "APPROVED"),
        (10, D(2026, 1, 1), 1, 4.0, "APPROVED"),
    ]
    a = build_series(entries(rows), TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 1))
    b = build_series(
        entries(list(reversed(rows))), TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 1)
    )
    assert a.meta["dataset_hash"] == b.meta["dataset_hash"]
    changed = build_series(
        entries([(10, D(2026, 1, 1), 0, 5.5, "APPROVED")] + rows[1:]),
        TWO_FEEDERS,
        cfg(),
        D(2026, 1, 1),
        D(2026, 1, 1),
    )
    assert changed.meta["dataset_hash"] != a.meta["dataset_hash"]
    other_cfg = build_series(
        entries(rows), TWO_FEEDERS, cfg(partial_policy="keep"), D(2026, 1, 1), D(2026, 1, 1)
    )
    assert (
        other_cfg.meta["dataset_hash"] != a.meta["dataset_hash"]
    )  # the configuration is part of the hash


def test_evaluate_spec_propagates_missing() -> None:
    df = pd.DataFrame(
        {
            "received_from_grid_mw": [1.0, 2.0],
            "local_generation_mw": [10.0, np.nan],
            "loadshed_mw": [0.0, 0.0],
            "demand_mw": [0.0, 0.0],
        }
    )
    out = evaluate_spec(df, LIN)
    assert out[0] == 11.0 and np.isnan(out[1])


def test_quality_summary_gaps_flat_runs_and_history() -> None:
    cov = coverage([(10, 1, D(2025, 12, 1), None)])
    rows = [(10, D(2026, 1, 1), h, 7.0, "APPROVED") for h in range(24)]  # 24 identical values
    rows += [
        (10, D(2026, 1, 2), h, 7.0 if h < 6 else 9.0, "APPROVED") for h in range(0, 20)
    ]  # 4 trailing gaps
    res = build_series(entries(rows), cov, cfg(), D(2026, 1, 1), D(2026, 1, 2))
    s = summarize(res.frame, res.coverage_changes)[0]
    assert s["slots"] == 48 and s["usable_hours"] == 44 and s["completeness_pct"] == 91.67
    assert s["longest_gap_hours"] == 4 and s["status_counts"]["MISSING"] == 4
    assert s["flat_runs_ge_24h"] == 1  # day 1 plus first 6 hours of day 2 = 30
    assert s["history"]["less_than_one_year"] is True and s["history"]["usable_days"] == 2
    assert s["negative_values"] == 0 and s["value_max"] == 9.0


def test_no_coverage_and_no_entries_yields_an_empty_dataset() -> None:
    res = build_series(entries([]), coverage([]), cfg(), D(2026, 1, 1), D(2026, 1, 3))
    assert res.frame.empty and res.coverage_changes == {}
    assert list(res.frame.columns)[:2] == ["pbs_id", "ts"]
    assert summarize(res.frame, res.coverage_changes) == []
    assert len(res.meta["dataset_hash"]) == 64


def test_every_series_timestamp_is_strictly_increasing_per_pbs() -> None:
    cov = coverage([(10, 1, D(2025, 12, 1), None)])
    for conv in ("HOUR_BEGINNING", None):
        f = build_series(
            entries([]), cov, cfg(hour_convention=conv), D(2026, 1, 1), D(2026, 1, 3)
        ).frame
        diffs = f.groupby("pbs_id")["ts"].diff().dropna().unique()
        assert list(diffs) == [pd.Timedelta(hours=1)]  # a regular hourly grid, no duplicates


# ---- Task 10 GATE-2: hourly means of sub-hour periods; each PBS's own day start ------------------------------------------------
def _half(rows):  # type: ignore[no-untyped-def]
    """Entries of 30-minute periods: (feeder, operational date, start 'HH:MM' on that date or the next, value)."""
    out = []
    for i, (feeder, day, start, value) in enumerate(rows):
        t = pd.Timestamp(f"{day} {start}", tz="Asia/Dhaka")
        out.append(
            {
                "entry_id": i,
                "assignment_id": feeder,
                "feeder_id": feeder,
                "pbs_id": 1,
                "entry_date": day,
                "period_start_at": t.to_pydatetime(),
                "period_end_at": (t + pd.Timedelta(minutes=30)).to_pydatetime(),
                "received_from_grid_mw": value,
                "local_generation_mw": None,
                "loadshed_mw": None,
                "demand_mw": None,
                "loss_mw": None,
                "status": "APPROVED",
                "recorded_at": datetime(2026, 1, 1),
            }
        )
    return pd.DataFrame(out)


def test_an_hour_is_the_mean_of_its_periods_only_when_all_are_present() -> None:
    e = _half(
        [
            (10, D(2026, 1, 1), "10:00", 4.0),
            (10, D(2026, 1, 1), "10:30", 6.0),  # complete: mean 5
            (11, D(2026, 1, 1), "10:00", 9.0),  # 10:30 missing: not reporting
            (10, D(2026, 1, 1), "11:00", 1.0),
            (10, D(2026, 1, 1), "11:30", None),
        ]
    )  # a period without value
    res = build_series(e, TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 1))
    ten = slot(res, D(2026, 1, 1), 10)
    assert (ten.value_raw, ten.feeders_reporting, ten.status) == (5.0, 1, "PARTIAL") and np.isnan(
        ten.value
    )  # SUM drops partial
    assert slot(res, D(2026, 1, 1), 11).status == "MISSING"
    mean = build_series(
        e, TWO_FEEDERS, cfg(feeder_aggregation="MEAN"), D(2026, 1, 1), D(2026, 1, 1)
    )
    assert slot(mean, D(2026, 1, 1), 10).value == 5.0
    fh = feeder_hours(
        e.assign(value=e["received_from_grid_mw"]).dropna(subset=["value"]), "Asia/Dhaka"
    )
    assert len(fh) == 1


def test_a_later_day_start_owns_the_next_morning_and_a_switch_to_an_earlier_start_cuts_the_old_day() -> (
    None
):
    six = pd.DataFrame(
        {
            "pbs_id": [1, 1],
            "effective_from": [D(2025, 1, 1), D(2026, 1, 3)],
            "effective_to": [D(2026, 1, 2), None],
            "day_start_minute": [360, 0],
        }
    )
    exp = pd.DataFrame(
        {
            "pbs_id": [1, 1, 1],
            "entry_date": pd.to_datetime([D(2026, 1, 1), D(2026, 1, 2), D(2026, 1, 3)]),
        }
    )
    s = hour_slots(exp, six, "Asia/Dhaka")
    by_day = {d.date(): g for d, g in s.groupby("entry_date")}
    assert (
        str(by_day[D(2026, 1, 1)].ts.iloc[0]) == "2026-01-01 06:00:00+06:00"
        and len(by_day[D(2026, 1, 1)]) == 24
    )
    assert len(by_day[D(2026, 1, 2)]) == 18  # 06:00 Jan 2 to 00:00 Jan 3 (U-5 takeover)
    assert (
        str(by_day[D(2026, 1, 3)].ts.iloc[0]) == "2026-01-03 00:00:00+06:00"
        and len(by_day[D(2026, 1, 3)]) == 24
    )
    assert s.ts.is_unique and list(by_day[D(2026, 1, 1)].entry_hour[:2]) == [6, 7]
    # a day start off the hour: the clock hour belongs to the operational date of its first minute
    late = pd.DataFrame(
        {
            "pbs_id": [1],
            "effective_from": [D(2025, 1, 1)],
            "effective_to": [None],
            "day_start_minute": [390],
        }
    )
    one = hour_slots(exp.iloc[:1], late, "Asia/Dhaka")
    assert str(one.ts.iloc[0]) == "2026-01-01 07:00:00+06:00" and len(one) == 24


def test_a_dataset_never_reads_demand_mw() -> None:
    """DEM-1: entered and derived demand must not mix in any dataset (training, evaluation, data quality): refused before any value."""
    e = entries([])
    for spec in (
        {"type": "COLUMN", "column": "demand_mw"},
        {
            "type": "LINEAR",
            "terms": [
                {"column": "received_from_grid_mw", "coefficient": 1},
                {"column": "demand_mw", "coefficient": 1},
            ],
        },
    ):
        with pytest.raises(SpecError, match="DEM-1"):
            build_series(e, TWO_FEEDERS, cfg(target_spec=spec), D(2026, 1, 1), D(2026, 1, 1))
