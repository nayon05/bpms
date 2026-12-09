"""Task 10 stage 10e against a real PostgreSQL: the forecasting dataset (GATE-2) and the anomaly scan on a sub-hour grid.

Versions and entries are created in SQL (the API path is in test_gate_end_to_end_api.py).
"""
from datetime import UTC, date, datetime

import pandas as pd
from sqlalchemy import Connection
from sqlalchemy.orm import Session

from app.features.anomalies.scan import fetch_rows
from app.ml.dataset import DatasetConfig
from app.ml.extract import build_dataset
from tests.integration.conftest import Seed
from tests.integration.test_gate_reports_api import _period, _world

SPEC = {"type": "COLUMN", "column": "received_from_grid_mw"}


def _cfg() -> DatasetConfig:
    return DatasetConfig(target_spec=SPEC, feeder_aggregation="SUM", eligible_statuses=("APPROVED",),
                         hour_convention="HOUR_BEGINNING")


def test_the_dataset_is_hourly_with_means_of_complete_sub_hour_periods_and_the_pbs_day_start(conn: Connection,
                                                                                             seed: Seed) -> None:
    w = _world(seed, conn)                                  # PH: 30-minute periods, day start 06:00, feeders F1 and F2
    for f, n, v in (("f1", 41, 10), ("f1", 42, 20), ("f2", 41, 4), ("f2", 42, 6),          # 02:00 on 01-11: complete, 15 + 5
                    ("f1", 1, 7), ("f2", 1, 8)):                                          # 06:00 on 01-10: only halves
        _period(conn, w, f, w["half"], "2026-01-10", n, 360, 30, r=v)
    db = Session(bind=conn)
    res = build_dataset(db, _cfg(), [w["ph"]], date(2026, 1, 10), date(2026, 1, 10), datetime(2030, 1, 1, tzinfo=UTC))
    f = res.frame
    assert len(f) == 24 and str(f.ts.iloc[0]) == "2026-01-10 06:00:00+06:00" and str(f.ts.iloc[-1]) == "2026-01-11 05:00:00+06:00"
    two = f[f.ts == pd.Timestamp("2026-01-11 02:00", tz="Asia/Dhaka")].iloc[0]
    assert (two.value, two.feeders_reporting, two.status) == (20.0, 2, "COMPLETE")
    six = f[f.ts == pd.Timestamp("2026-01-10 06:00", tz="Asia/Dhaka")].iloc[0]
    assert (six.feeders_reporting, six.status) == (0, "MISSING")                       # halves never fill an hour
    assert res.meta["non_standard_day_start"] is True


def test_the_anomaly_scan_reads_each_period_length(conn: Connection, seed: Seed) -> None:
    w = _world(seed, conn)
    _period(conn, w, "f1", w["half"], "2026-01-10", 3, 360, 30)
    seed.entry(w["a_f3"], w["f3"], w["ps"], w["u"], date="2026-01-10", hour=4, status="APPROVED")
    rows = {r.feeder_id: r for r in fetch_rows(Session(bind=conn), date(2026, 1, 10), date(2026, 1, 10), None)}
    assert rows[w["f1"]].period_minutes == 30 and rows[w["f3"]].period_minutes == 60
