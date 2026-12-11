"""GF-1: the hourly series of ONE feeder (`app.ml.dataset.build_feeder_series`), pure."""

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.ml.dataset import DatasetConfig, build_feeder_series, build_series, feeder_coverage_days
from app.ml.target import SpecError
from app.shared.operational_time import period_from_legacy

D = date
SPEC = {"type": "COLUMN", "column": "received_from_grid_mw"}
CFG = DatasetConfig(
    target_spec=SPEC,
    feeder_aggregation="SUM",
    eligible_statuses=("APPROVED", "CORRECTED", "LOCKED"),
    hour_convention="HOUR_BEGINNING",
)


def entries(rows):  # type: ignore[no-untyped-def]
    """rows: (feeder, pbs, day, hour, received_from_grid_mw, status)."""
    cols = [
        "entry_id",
        "assignment_id",
        "feeder_id",
        "pbs_id",
        "entry_date",
        "received_from_grid_mw",
        "local_generation_mw",
        "loadshed_mw",
        "demand_mw",
        "loss_mw",
        "status",
        "recorded_at",
    ]
    out, starts = [], []
    for i, (feeder, pbs, day, hour, recv, status) in enumerate(rows):
        out.append(
            [i, 1, feeder, pbs, day, recv, None, None, None, None, status, datetime(2026, 1, 1)]
        )
        starts.append(period_from_legacy(day, hour).start_at)
    df = pd.DataFrame(out, columns=cols)
    df["period_start_at"] = starts
    df["period_end_at"] = [t + timedelta(hours=1) for t in starts]
    return df


def coverage(rows):  # type: ignore[no-untyped-def]
    return pd.DataFrame(rows, columns=["feeder_id", "pbs_id", "effective_from", "effective_to"])


def test_coverage_days_follow_the_feeders_own_assignments_inclusive():
    cov = coverage(
        [
            (7, 1, D(2026, 1, 1), D(2026, 1, 2)),
            (7, 2, D(2026, 1, 3), None),
            (8, 1, D(2026, 1, 1), None),  # another feeder: ignored
        ]
    )
    days = feeder_coverage_days(cov, 7, D(2026, 1, 2), D(2026, 1, 4))
    assert list(days["pbs_id"]) == [1, 2, 2]
    assert [d.date() for d in days["entry_date"]] == [D(2026, 1, 2), D(2026, 1, 3), D(2026, 1, 4)]
    assert set(days["feeders_expected"]) == {1}
    assert feeder_coverage_days(cov, 9, D(2026, 1, 1), D(2026, 1, 4)).empty


def test_the_series_spans_a_reassignment_and_counts_each_entry_under_its_own_pbs():
    cov = coverage([(7, 1, D(2026, 1, 1), D(2026, 1, 1)), (7, 2, D(2026, 1, 2), None)])
    rows = [(7, 1, D(2026, 1, 1), h, 10.0 + h, "APPROVED") for h in range(24)]
    rows += [(7, 2, D(2026, 1, 2), h, 50.0 + h, "APPROVED") for h in range(24)]
    rows += [
        (7, 1, D(2026, 1, 2), 5, 999.0, "APPROVED")
    ]  # under the OLD PBS after the move: not this hour's value
    res = build_feeder_series(entries(rows), cov, CFG, 7, D(2026, 1, 1), D(2026, 1, 2))
    f = res.frame
    assert len(f) == 48 and set(f["feeder_id"]) == {7}
    assert list(f["pbs_id"][:24]) == [1] * 24 and list(f["pbs_id"][24:]) == [2] * 24
    assert f["value"].iloc[24 + 5] == 55.0
    assert (f["status"] == "COMPLETE").all() and f["value_usable"].all()
    assert res.coverage_changes == {7: [D(2026, 1, 2)]}
    assert res.meta["subject"] == {"feeder_id": 7} and len(res.meta["dataset_hash"]) == 64


def test_missing_hours_are_nan_never_zero_and_unassigned_days_are_not_expected():
    cov = coverage([(7, 1, D(2026, 1, 2), None)])  # not assigned on Jan 1
    rows = [(7, 1, D(2026, 1, 2), h, 3.0, "APPROVED") for h in range(23)]  # hour 23 missing
    rows += [(7, 1, D(2026, 1, 2), 23, 4.0, "DRAFT")]  # ineligible: still missing
    f = build_feeder_series(entries(rows), cov, CFG, 7, D(2026, 1, 1), D(2026, 1, 2)).frame
    assert len(f) == 24  # Jan 1 has no slots at all
    last = f.iloc[-1]
    assert last["status"] == "MISSING" and np.isnan(last["value"]) and not last["value_usable"]
    assert last["feeders_reporting"] == 0 and last["feeders_expected"] == 1


def test_the_hour_slots_come_from_the_schedule_of_the_assigned_pbs():
    cov = coverage([(7, 2, D(2026, 1, 1), None)])
    starts = pd.DataFrame(
        [(2, D(2020, 1, 1), None, 360)],
        columns=["pbs_id", "effective_from", "effective_to", "day_start_minute"],
    )
    f = build_feeder_series(entries([]), cov, CFG, 7, D(2026, 1, 1), D(2026, 1, 1), starts).frame
    assert len(f) == 24 and f["ts"].iloc[0].hour == 6  # PBS 2's operational day starts at 06:00
    assert (f["status"] == "MISSING").all()


def test_the_same_refusals_as_pbs_datasets_apply():
    cov = coverage([(7, 1, D(2026, 1, 1), None)])
    demand = DatasetConfig(
        target_spec={"type": "COLUMN", "column": "demand_mw"},
        feeder_aggregation="SUM",
        eligible_statuses=("APPROVED",),
        hour_convention="HOUR_BEGINNING",
    )
    with pytest.raises(SpecError):  # DEM-1c
        build_feeder_series(entries([]), cov, demand, 7, D(2026, 1, 1), D(2026, 1, 1))
    ending = DatasetConfig(**{**CFG.__dict__, "hour_convention": "HOUR_ENDING"})
    with pytest.raises(SpecError):  # U-1
        build_feeder_series(entries([]), cov, ending, 7, D(2026, 1, 1), D(2026, 1, 1))


def test_a_feeder_hash_differs_from_the_pbs_hash_of_the_same_values():
    cov = coverage([(7, 1, D(2026, 1, 1), None)])
    rows = [(7, 1, D(2026, 1, 1), h, 1.0, "APPROVED") for h in range(24)]
    feeder = build_feeder_series(entries(rows), cov, CFG, 7, D(2026, 1, 1), D(2026, 1, 1))
    pbs = build_series(entries(rows), cov, CFG, D(2026, 1, 1), D(2026, 1, 1))
    assert feeder.frame["value"].tolist() == pbs.frame["value"].tolist()
    assert feeder.meta["dataset_hash"] != pbs.meta["dataset_hash"]
