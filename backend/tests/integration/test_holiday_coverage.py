"""D-07: declared holiday-calendar coverage and holiday-aware forecasting, against REAL PostgreSQL (TEST_DATABASE_URL)."""

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.jobs import queue
from app.ml.errors import HolidayCoverageError
from app.ml.features import HOLIDAY_FEATURE_COLUMNS, build_features
from app.ml.holidays import HolidayContext
from app.ml.models import fit_final_model
from app.ml.tasks import run_forecast_job
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import force_reserved, headers_for
from tests.integration.ml_helpers import (
    approved_target,
    declare_holiday_coverage,
    model_version,
    settings_with_tmp_artifacts,
)
from tests.integration.test_worker_e2e import load_entries, pbs_with_feeder, superuser
from tests.unit.synth import make_series

URL = "/api/v1/holiday-coverage"


def test_only_a_super_admin_declares_coverage_and_every_change_is_a_new_audited_version(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    p = seed.pbs(seed.zone())
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    pa = headers_for(client, conn, seed, "PBS_ADMIN", "pa@example.test", p)
    o = client.get(URL, headers=su).json()
    assert o["current"] is None and o["versions"] == [] and o["holidays_in_coverage"] == 0
    assert client.get(URL, headers=pa).status_code == 403
    body = {
        "covered_from": "2025-01-01",
        "covered_to": "2026-12-31",
        "reason": "official 2025-2026 gazette entered",
    }
    assert client.post(f"{URL}/versions", headers=pa, json=body).status_code == 403
    rid = seed.one(
        "INSERT INTO roles (name, description) VALUES ('T_CAL', 'test role') RETURNING id"
    )
    force_reserved(conn, rid, "schedules:manage", "schedules:read")
    custom = headers_for(client, conn, seed, "T_CAL", "cal@example.test", p)
    assert (
        client.post(f"{URL}/versions", headers=custom, json=body).status_code == 403
    )  # permission without the role
    r = client.post(f"{URL}/versions", headers=su, json=body)
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["version_no"] == 1 and v["covered_to"] == "2026-12-31" and v["current"] is True
    conn.execute(
        text(
            "INSERT INTO tou_holiday_calendar_entries (holiday_date, name, add_reason) VALUES "
            "('2026-03-26', 'Independence Day', 'test'), ('2027-02-21', 'Language Day', 'test')"
        )
    )
    o = client.get(URL, headers=su).json()
    assert (
        o["holidays_in_coverage"] == 1
        and o["calendar_revision"] >= 2
        and o["current"]["version_no"] == 1
    )
    assert (
        client.post(f"{URL}/versions", headers=su, json=body).json()["error"]["code"]
        == "nothing_to_change"
    )
    withdrawn = client.post(f"{URL}/versions", headers=su, json={"reason": "gazette under review"})
    assert withdrawn.status_code == 201 and withdrawn.json()["covered_from"] is None
    audit = conn.execute(
        text(
            "SELECT old_values, new_values FROM audit_logs WHERE action = 'holiday_coverage.change' "
            "ORDER BY id"
        )
    ).all()
    assert (
        len(audit) == 2
        and audit[1][0]["covered_to"] == "2026-12-31"
        and audit[1][1]["covered_from"] is None
    )
    for bad in (
        {"covered_from": "2026-01-01", "reason": "only one date"},
        {"covered_from": "2026-02-01", "covered_to": "2026-01-01", "reason": "backwards"},
        {"covered_from": "2026-01-01", "covered_to": "2026-02-01", "reason": " "},
    ):
        assert client.post(f"{URL}/versions", headers=su, json=bad).status_code == 422, bad


def test_nothing_declared_and_nothing_to_withdraw_is_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    r = client.post(f"{URL}/versions", headers=su, json={"reason": "withdraw nothing"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "nothing_to_change"


def test_the_database_keeps_an_immutable_gapless_history_stamped_by_its_own_clock(
    conn: Connection,
) -> None:
    ins = (
        "INSERT INTO holiday_coverage_versions (version_no, covered_from, covered_to, effective_from, reason) "
        "VALUES (:n, :f, :t, :e, 'db test')"
    )
    assert "follow the latest" in expect_db_error(
        conn, ins, {"n": 2, "f": "2026-01-01", "t": "2026-12-31", "e": "2000-01-01"}
    )
    conn.execute(text(ins), {"n": 1, "f": "2026-01-01", "t": "2026-12-31", "e": "1999-01-01"})
    assert conn.execute(
        text("SELECT effective_from > now() - interval '1 minute' FROM holiday_coverage_versions")
    ).scalar_one()
    assert "immutable" in expect_db_error(
        conn, "UPDATE holiday_coverage_versions SET reason = 'changed'"
    )
    assert "cannot be deleted" in expect_db_error(conn, "DELETE FROM holiday_coverage_versions")
    for f, t in (("2026-01-01", None), (None, "2026-01-01"), ("2026-02-01", "2026-01-01")):
        assert "ck_holiday_coverage_range" in expect_db_error(
            conn, ins, {"n": 2, "f": f, "t": t, "e": "2000-01-01"}
        )


def _holiday_model(seed: Seed, settings, target: int, feeder: int, uid: int) -> int:  # type: ignore[no-untyped-def]
    ctx = HolidayContext(frozenset(), date(2000, 1, 1), date(2100, 1, 1), 0, 1, "Asia/Dhaka")
    f = build_features(make_series(days=30, seed=5), horizons=(1, 24), holidays=ctx).dropna(
        subset=["y"]
    )
    model = fit_final_model("hist_gbr", f, columns=list(HOLIDAY_FEATURE_COLUMNS))
    return model_version(
        seed,
        settings,
        target,
        None,
        uid,
        feeder_id=feeder,
        status="ACTIVE",
        model=model,
        feature_spec={"horizons": [1, 24], "feature_columns": list(HOLIDAY_FEATURE_COLUMNS)},
    )


def _forecast(conn: Connection, settings, mid: int) -> dict:  # type: ignore[no-untyped-def,type-arg]
    with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
        return run_forecast_job(
            db,
            queue.ClaimedJob(0, "FORECAST", {"model_version_id": mid}, 1, 3),
            settings,
            now=datetime.now(UTC),
        )


def test_old_models_forecast_unchanged_and_holiday_models_pin_the_calendar_in_force(
    conn: Connection, seed: Seed
) -> None:
    settings = settings_with_tmp_artifacts()
    uid, _ = superuser(conn, seed)
    pbs, feeder, assignment = pbs_with_feeder(seed, "H")
    idx = load_entries(conn, pbs, feeder, assignment, uid, days=10)
    target = approved_target(seed, uid)
    retired = model_version(seed, settings, target, pbs, uid, status="ACTIVE")  # a PBS-level model
    assert _forecast(conn, settings, retired) == {
        "skipped": f"model {retired} is a retired PBS-level model"
    }  # GF-11
    old = model_version(
        seed, settings, target, None, uid, feeder_id=feeder, status="ACTIVE"
    )  # pre-D-07: no feature_columns stored
    res = _forecast(conn, settings, old)
    assert res["holidays"] is None and res["inserted"] == 2
    assert (
        conn.execute(
            text(
                "SELECT count(*) FROM power_forecasts WHERE model_version_id = :m AND holiday_calendar_revision IS NULL "
                "AND holiday_coverage_version IS NULL"
            ),
            {"m": old},
        ).scalar_one()
        == 2
    )

    pbs2, feeder2, assignment2 = pbs_with_feeder(seed, "J")
    load_entries(conn, pbs2, feeder2, assignment2, uid, days=10)
    new = _holiday_model(seed, settings, target, feeder2, uid)
    with pytest.raises(
        HolidayCoverageError, match="declared coverage is nothing"
    ):  # never 'no holiday' by default
        _forecast(conn, settings, new)
    last_day = idx[-1].tz_convert("Asia/Dhaka").date()
    declare_holiday_coverage(conn, "2000-01-01", last_day.isoformat())  # tomorrow is not covered
    with pytest.raises(HolidayCoverageError, match="This forecast needs the holiday calendar"):
        _forecast(conn, settings, new)
    cov = declare_holiday_coverage(conn, "2000-01-01", (last_day + timedelta(days=5)).isoformat())
    conn.execute(
        text(
            "INSERT INTO tou_holiday_calendar_entries (holiday_date, name, add_reason) VALUES (:d, 'Eid', 'test')"
        ),
        {"d": last_day + timedelta(days=1)},
    )
    rev = conn.execute(
        text("SELECT max(revision_no) FROM tou_holiday_calendar_revisions")
    ).scalar_one()
    res = _forecast(conn, settings, new)
    assert (
        res["inserted"] == 2
        and res["holidays"]["calendar_revision"] == rev
        and res["holidays"]["coverage_version"] == cov
    )
    pins = conn.execute(
        text(
            "SELECT DISTINCT holiday_calendar_revision, holiday_coverage_version FROM power_forecasts "
            "WHERE model_version_id = :m"
        ),
        {"m": new},
    ).all()
    assert pins == [(rev, cov)]


def test_forecast_pins_are_both_or_neither(conn: Connection, seed: Seed) -> None:
    settings = settings_with_tmp_artifacts()
    uid, _ = superuser(conn, seed)
    pbs, _, _ = pbs_with_feeder(seed, "K")
    target = approved_target(seed, uid)
    mid = model_version(seed, settings, target, pbs, uid, status="ACTIVE", real_artifact=False)
    ins = (
        "INSERT INTO power_forecasts (pbs_id, target_definition_id, model_version_id, forecast_origin, target_ts, horizon_hours, "
        "predicted_mw, input_cutoff, data_quality_status, holiday_calendar_revision, holiday_coverage_version) "
        "VALUES (:p, :t, :m, now(), now() + interval '1 hour', 1, 5, now(), 'OK', :r, :c)"
    )
    for r, c in ((1, None), (None, 1), (-1, 1)):
        assert "ck_forecast_holiday_pin" in expect_db_error(
            conn, ins, {"p": pbs, "t": target, "m": mid, "r": r, "c": c}
        )


def test_the_context_is_the_calendar_and_coverage_as_they_stood_at_the_instant(
    conn: Connection,
) -> None:
    from app.features.holiday_coverage.repository import context_at

    before = conn.execute(text("SELECT clock_timestamp() - interval '1 hour'")).scalar_one()
    conn.execute(
        text(
            "INSERT INTO tou_holiday_calendar_entries (holiday_date, name, add_reason) VALUES ('2026-03-26', 'Day', 'test')"
        )
    )
    declare_holiday_coverage(conn, "2026-01-01", "2026-12-31")
    after = conn.execute(text("SELECT clock_timestamp() + interval '1 hour'")).scalar_one()
    with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
        then, now = context_at(db, before, "Asia/Dhaka"), context_at(db, after, "Asia/Dhaka")
    assert (
        then.calendar_revision == 0
        and then.holidays == frozenset()
        and then.coverage_version is None
        and then.covered_from is None
    )
    assert (
        now.calendar_revision >= 1
        and date(2026, 3, 26) in now.holidays
        and now.coverage_version == 1
    )
    assert now.covered_from == date(2026, 1, 1) and now.covered_to == date(2026, 12, 31)
