"""Prediction intervals in the database and through the API (real PostgreSQL; needs TEST_DATABASE_URL).

The interval maths, the publication gate and the row-bounds decision are proved by tests/unit/test_intervals.py (executed without a
database). Here: the constraint that keeps a stored interval well-formed, and what the API returns when a row carries bounds.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.config import Settings, get_settings
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import headers_for
from tests.integration.ml_helpers import approved_target, model_version, settings_with_tmp_artifacts

API = "/api/v1/forecasting"
FC = (
    "INSERT INTO power_forecasts (pbs_id, target_definition_id, model_version_id, forecast_origin, target_ts, horizon_hours, "
    "predicted_mw, lower_mw, upper_mw, interval_level, input_cutoff, data_quality_status) VALUES "
    "(:p, :t, :m, CAST(:o AS timestamptz), CAST(:ts AS timestamptz), :h, :v, :lo, :up, :lv, now(), 'OK')"
)
ORIGIN = "2026-01-10T10:00:00+06"


def row(h: int = 1, **kw):  # type: ignore[no-untyped-def]
    ts = {
        1: "2026-01-10T11:00:00+06",
        2: "2026-01-10T12:00:00+06",
        3: "2026-01-10T13:00:00+06",
        4: "2026-01-10T14:00:00+06",
        5: "2026-01-10T15:00:00+06",
        6: "2026-01-10T16:00:00+06",
        7: "2026-01-10T17:00:00+06",
        8: "2026-01-10T18:00:00+06",
        24: "2026-01-11T10:00:00+06",
    }[h]
    base = dict(o=ORIGIN, ts=ts, h=h, v=100.0, lo=None, up=None, lv=None)
    base.update(kw)
    return base


def world(seed: Seed):  # type: ignore[no-untyped-def]
    pbs = seed.pbs(seed.zone("ZI"), "PI")
    u = seed.user()
    t = approved_target(seed, u)
    settings = settings_with_tmp_artifacts()
    m = model_version(seed, settings, t, pbs, u, status="ACTIVE", real_artifact=False)
    return pbs, t, m, settings


def test_a_well_formed_interval_and_a_point_forecast_are_both_accepted(
    seed: Seed, conn: Connection
) -> None:
    pbs, t, m, _ = world(seed)
    base = dict(p=pbs, t=t, m=m)
    conn.execute(text(FC), {**base, **row(1)})  # no interval at all
    conn.execute(
        text(FC), {**base, **row(2, lo=92.5, up=107.5, lv=0.8)}
    )  # lower <= predicted <= upper
    conn.execute(text(FC), {**base, **row(3, lo=0, up=130.0, lv=0.8)})  # lower may be exactly zero
    conn.execute(text(FC), {**base, **row(4, lo=100.0, up=100.0, lv=0.5)})  # degenerate but valid


@pytest.mark.parametrize(
    "h, kw",
    [
        (1, dict(lo=90, up=110)),  # bounds without a level
        (2, dict(lv=0.8)),  # a level without bounds
        (3, dict(lo=90, lv=0.8)),  # only one bound
        (4, dict(up=110, lv=0.8)),
        (5, dict(lo=101, up=110, lv=0.8)),  # lower above the prediction
        (6, dict(lo=90, up=99, lv=0.8)),  # upper below the prediction
        (7, dict(lo=-1, up=110, lv=0.8)),  # negative lower bound
        (8, dict(lo=90, up=110, lv=0.4)),  # level below 0.5
        (24, dict(lo=90, up=110, lv=1.0)),  # level of 1 (a certainty is not an interval)
    ],
)
def test_malformed_intervals_are_rejected_by_the_database(
    seed: Seed, conn: Connection, h: int, kw: dict
) -> None:  # type: ignore[type-arg]
    pbs, t, m, _ = world(seed)
    assert "ck_forecast_interval_valid" in expect_db_error(
        conn, FC, {**dict(p=pbs, t=t, m=m), **row(h, **kw)}
    )


def use_settings(client: TestClient, settings: Settings) -> None:
    client.app.dependency_overrides[get_settings] = lambda: settings  # type: ignore[attr-defined]


FC_FEEDER = FC.replace("(pbs_id,", "(feeder_id,")


def feeder_world(seed: Seed):  # type: ignore[no-untyped-def]
    """GF-11: the PBS forecast is the sum of its feeders' forecasts; one ACTIVE feeder model of a feeder assigned to the PBS."""
    pbs = seed.pbs(seed.zone("ZJ"), "PJ")
    feeder = seed.feeder(seed.grid("GJ"), "FJ")
    seed.assignment(feeder, pbs, "2025-01-01")
    u = seed.user()
    t = approved_target(seed, u)
    settings = settings_with_tmp_artifacts()
    m = model_version(
        seed, settings, t, None, u, feeder_id=feeder, status="ACTIVE", real_artifact=False
    )
    return pbs, feeder, t, m, settings


def test_feeder_bounds_are_stored_but_never_summed_into_a_pbs_interval(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    # GF-15: a feeder row may carry a well-formed interval, but a sum of feeder intervals is not a valid PBS interval
    pbs, feeder, t, m, settings = feeder_world(seed)
    use_settings(client, settings)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "iv@example.test", pbs)
    base = dict(p=feeder, t=t, m=m)
    conn.execute(text(FC_FEEDER), {**base, **row(1, lo=92.5, up=107.5, lv=0.8)})
    conn.execute(text(FC_FEEDER), {**base, **row(24)})  # a point without bounds
    body = client.get(f"{API}/pbs/{pbs}", headers=op).json()
    assert body["availability"] == "OK"
    assert body["intervals_available"] is False and body["interval_level"] is None
    by_h = {p["horizon_hours"]: p for p in body["points"]}
    assert float(by_h[1]["predicted_mw"]) == 100.0 and by_h[1]["status"] == "COMPLETE"
    assert all(p["lower_mw"] is None and p["upper_mw"] is None for p in body["points"])
    assert any("cannot be added up into a valid interval" in n for n in body["notes"])
    assert any("not an accuracy claim" in n for n in body["notes"])


def test_without_bounds_the_api_still_says_intervals_are_unavailable(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pbs, feeder, t, m, settings = feeder_world(seed)
    use_settings(client, settings)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "nobounds@example.test", pbs)
    conn.execute(text(FC_FEEDER), {**dict(p=feeder, t=t, m=m), **row(1)})
    body = client.get(f"{API}/pbs/{pbs}", headers=op).json()
    assert body["intervals_available"] is False and body["interval_level"] is None
    assert body["points"][0]["lower_mw"] is None and body["points"][0]["upper_mw"] is None
