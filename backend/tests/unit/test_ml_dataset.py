from datetime import date, datetime

import numpy as np
import pandas as pd

from app.ml.dataset import DatasetConfig, build_series, dataset_hash, evaluate_spec, expected_feeders, interval_start
from app.ml.quality import summarize

D = date
SPEC = {"type": "COLUMN", "column": "received_from_grid_mw"}
LIN = {"type": "LINEAR", "terms": [{"column": "received_from_grid_mw", "coefficient": 1},
                                   {"column": "local_generation_mw", "coefficient": 1}]}
ELIGIBLE = ("APPROVED", "CORRECTED", "LOCKED")


def cfg(**kw):  # type: ignore[no-untyped-def]
    base = dict(target_spec=SPEC, feeder_aggregation="SUM", eligible_statuses=ELIGIBLE, hour_convention="HOUR_BEGINNING")
    base.update(kw)
    return DatasetConfig(**base)


def entries(rows):  # type: ignore[no-untyped-def]
    cols = ["entry_id", "assignment_id", "feeder_id", "pbs_id", "entry_date", "entry_hour", "received_from_grid_mw",
            "local_generation_mw", "loadshed_mw", "demand_mw", "status", "recorded_at"]
    out = []
    for i, r in enumerate(rows):
        feeder, day, hour, recv, status = r[:5]
        local = r[5] if len(r) > 5 else None
        out.append([i, feeder, feeder, 1, day, hour, recv, local, None, None, status, datetime(2026, 1, 1)])
    return pd.DataFrame(out, columns=cols)


def coverage(rows):  # type: ignore[no-untyped-def]
    return pd.DataFrame(rows, columns=["feeder_id", "pbs_id", "effective_from", "effective_to"])


TWO_FEEDERS = coverage([(10, 1, D(2025, 12, 1), None), (11, 1, D(2025, 12, 1), None)])


def slot(res, day, hour):  # type: ignore[no-untyped-def]
    f = res.frame
    return f[(f.entry_date == pd.Timestamp(day)) & (f.entry_hour == hour)].iloc[0]


def test_sum_complete_partial_missing_and_policy() -> None:
    e = entries([(10, D(2026, 1, 1), 0, 5.0, "APPROVED"), (11, D(2026, 1, 1), 0, 3.0, "APPROVED"),
                 (10, D(2026, 1, 1), 1, 4.0, "APPROVED")])
    res = build_series(e, TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 2))
    assert len(res.frame) == 48                                          # 2 days x 24 expected slots, none invented
    h0, h1, h2 = slot(res, D(2026, 1, 1), 0), slot(res, D(2026, 1, 1), 1), slot(res, D(2026, 1, 1), 2)
    assert (h0.value, h0.status, h0.feeders_reporting) == (8.0, "COMPLETE", 2)
    assert h1.status == "PARTIAL" and np.isnan(h1.value) and h1.value_raw == 4.0 and not h1.value_usable
    assert h2.status == "MISSING" and np.isnan(h2.value)                 # gaps are recorded, never filled
    kept = build_series(e, TWO_FEEDERS, cfg(partial_policy="keep"), D(2026, 1, 1), D(2026, 1, 2))
    assert slot(kept, D(2026, 1, 1), 1).value == 4.0 and slot(kept, D(2026, 1, 1), 1).status == "PARTIAL"


def test_mean_and_max_keep_partial_values() -> None:
    e = entries([(10, D(2026, 1, 1), 0, 6.0, "APPROVED")])               # one feeder of two reports
    for agg in ("MEAN", "MAX"):
        res = build_series(e, TWO_FEEDERS, cfg(feeder_aggregation=agg), D(2026, 1, 1), D(2026, 1, 1))
        s = slot(res, D(2026, 1, 1), 0)
        assert s.value == 6.0 and s.status == "PARTIAL"                  # usable (repeated totals) but flagged
    e2 = entries([(10, D(2026, 1, 1), 0, 6.0, "APPROVED"), (11, D(2026, 1, 1), 0, 8.0, "APPROVED")])
    assert slot(build_series(e2, TWO_FEEDERS, cfg(feeder_aggregation="MEAN"), D(2026, 1, 1), D(2026, 1, 1)), D(2026, 1, 1), 0).value == 7.0
    assert slot(build_series(e2, TWO_FEEDERS, cfg(feeder_aggregation="MAX"), D(2026, 1, 1), D(2026, 1, 1)), D(2026, 1, 1), 0).value == 8.0


def test_ineligible_status_and_missing_inputs_do_not_count() -> None:
    e = entries([(10, D(2026, 1, 1), 0, 5.0, "APPROVED"), (11, D(2026, 1, 1), 0, 3.0, "DRAFT")])
    s = slot(build_series(e, TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 1)), D(2026, 1, 1), 0)
    assert s.feeders_reporting == 1 and s.status == "PARTIAL"
    # LINEAR target: a feeder missing one needed input is NOT reporting (never treated as zero)
    e = entries([(10, D(2026, 1, 1), 0, 5.0, "APPROVED", 2.0), (11, D(2026, 1, 1), 0, 3.0, "APPROVED", None)])
    res = build_series(e, TWO_FEEDERS, cfg(target_spec=LIN, feeder_aggregation="MAX"), D(2026, 1, 1), D(2026, 1, 1))
    s = slot(res, D(2026, 1, 1), 0)
    assert s.feeders_reporting == 1 and s.value == 7.0


def test_over_reported_when_entries_exceed_known_coverage() -> None:
    cov = coverage([(10, 1, D(2025, 12, 1), None)])
    e = entries([(10, D(2026, 1, 1), 0, 5.0, "APPROVED"), (11, D(2026, 1, 1), 0, 3.0, "APPROVED")])
    assert slot(build_series(e, cov, cfg(), D(2026, 1, 1), D(2026, 1, 1)), D(2026, 1, 1), 0).status == "OVER_REPORTED"


def test_expected_feeders_follow_assignment_coverage_and_changes_are_flagged() -> None:
    cov = coverage([(10, 1, D(2025, 12, 1), None), (11, 1, D(2026, 1, 3), D(2026, 1, 4)),
                    (12, 2, D(2026, 1, 2), None)])
    exp = expected_feeders(cov, D(2026, 1, 1), D(2026, 1, 5))
    per = {(r.pbs_id, r.entry_date.date()): r.feeders_expected for r in exp.itertuples()}
    assert per[(1, D(2026, 1, 2))] == 1 and per[(1, D(2026, 1, 3))] == 2 and per[(1, D(2026, 1, 5))] == 1
    assert (2, D(2026, 1, 1)) not in per                                 # no coverage -> no slots at all
    res = build_series(entries([]), cov, cfg(), D(2026, 1, 1), D(2026, 1, 5))
    assert res.coverage_changes[1] == [D(2026, 1, 3), D(2026, 1, 5)]
    assert res.coverage_changes[2] == []
    assert set(res.frame.status) == {"MISSING"}                          # empty input must not crash or invent data


def test_hour_conventions_map_to_interval_start() -> None:
    d, h = pd.Series([D(2026, 1, 1), D(2026, 1, 1)]), pd.Series([0, 1])
    begin = interval_start(d, h, "HOUR_BEGINNING", "Asia/Dhaka")
    end = interval_start(d, h, "HOUR_ENDING", "Asia/Dhaka")
    assert str(begin[0]) == "2026-01-01 00:00:00+06:00" and str(begin[1]) == "2026-01-01 01:00:00+06:00"
    assert str(end[0]) == "2025-12-31 23:00:00+06:00" and str(end[1]) == "2026-01-01 00:00:00+06:00"


def test_hash_is_deterministic_order_independent_and_sensitive() -> None:
    rows = [(10, D(2026, 1, 1), 0, 5.0, "APPROVED"), (11, D(2026, 1, 1), 0, 3.0, "APPROVED"),
            (10, D(2026, 1, 1), 1, 4.0, "APPROVED")]
    a = build_series(entries(rows), TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 1))
    b = build_series(entries(list(reversed(rows))), TWO_FEEDERS, cfg(), D(2026, 1, 1), D(2026, 1, 1))
    assert a.meta["dataset_hash"] == b.meta["dataset_hash"]
    changed = build_series(entries([(10, D(2026, 1, 1), 0, 5.5, "APPROVED")] + rows[1:]), TWO_FEEDERS, cfg(),
                           D(2026, 1, 1), D(2026, 1, 1))
    assert changed.meta["dataset_hash"] != a.meta["dataset_hash"]
    other_conv = build_series(entries(rows), TWO_FEEDERS, cfg(hour_convention="HOUR_ENDING"), D(2026, 1, 1), D(2026, 1, 1))
    assert other_conv.meta["dataset_hash"] != a.meta["dataset_hash"]


def test_evaluate_spec_propagates_missing() -> None:
    df = pd.DataFrame({"received_from_grid_mw": [1.0, 2.0], "local_generation_mw": [10.0, np.nan],
                       "loadshed_mw": [0.0, 0.0], "demand_mw": [0.0, 0.0]})
    out = evaluate_spec(df, LIN)
    assert out[0] == 11.0 and np.isnan(out[1])


def test_quality_summary_gaps_flat_runs_and_history() -> None:
    cov = coverage([(10, 1, D(2025, 12, 1), None)])
    rows = [(10, D(2026, 1, 1), h, 7.0, "APPROVED") for h in range(24)]            # 24 identical values
    rows += [(10, D(2026, 1, 2), h, 7.0 if h < 6 else 9.0, "APPROVED") for h in range(0, 20)]  # 4 trailing gaps
    res = build_series(entries(rows), cov, cfg(), D(2026, 1, 1), D(2026, 1, 2))
    s = summarize(res.frame, res.coverage_changes)[0]
    assert s["slots"] == 48 and s["usable_hours"] == 44 and s["completeness_pct"] == 91.67
    assert s["longest_gap_hours"] == 4 and s["status_counts"]["MISSING"] == 4
    assert s["flat_runs_ge_24h"] == 1                                              # day 1 plus first 6 hours of day 2 = 30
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
    for conv in ("HOUR_BEGINNING", "HOUR_ENDING"):
        f = build_series(entries([]), cov, cfg(hour_convention=conv), D(2026, 1, 1), D(2026, 1, 3)).frame
        diffs = f.groupby("pbs_id")["ts"].diff().dropna().unique()
        assert list(diffs) == [pd.Timedelta(hours=1)]                    # a regular hourly grid, no duplicates
