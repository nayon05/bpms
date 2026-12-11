"""D-02: the central, versioned entry-eligibility policy against REAL PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise).
Versions use the real database clock: they are scheduled hours or days ahead, never at fixed calendar dates."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.jobs.states import JobType
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import force_reserved, headers_for
from tests.integration.ml_helpers import (
    approved_target,
    declare_holiday_coverage,
    settings_with_tmp_artifacts,
)
from tests.integration.test_worker_e2e import CTX, OVERRIDES, S, pbs_with_feeder, sf, superuser
from tests.unit.synth import make_series
from workers.main import process_one

URL = "/api/v1/eligibility-policy"


def in_hours(n: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=n)).isoformat()


def create(
    client: TestClient,
    h: dict[str, str],
    statuses: object,
    when: str,
    reason: str = "agreed with planning",
):  # type: ignore[no-untyped-def]
    return client.post(
        f"{URL}/versions",
        headers=h,
        json={"statuses": statuses, "effective_from": when, "reason": reason},
    )


def audit_actions(conn: Connection, entity_id: int) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            text(
                "SELECT action FROM audit_logs WHERE entity_type = 'entry_eligibility_policy_version' "
                "AND entity_id = :i ORDER BY id"
            ),
            {"i": str(entity_id)},
        )
    ]


# ---- administration ---------------------------------------------------------------------------------------------------
def test_the_baseline_is_approved_corrected_locked_and_draft_is_never_a_choice(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    body = client.get(URL, headers=h).json()
    assert body["default"] == ["APPROVED", "CORRECTED", "LOCKED"]
    assert body["choices"] == ["SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"]
    cur = body["current"]
    assert (cur["version_no"], cur["statuses"], cur["state"], cur["cancellable"]) == (
        1,
        ["APPROVED", "CORRECTED", "LOCKED"],
        "CURRENT",
        False,
    )


def test_only_a_super_admin_can_read_or_change_it(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    p = seed.pbs(seed.zone())
    for role, email in (
        ("PBS_ADMIN", "pa@example.test"),
        ("PBS_OPERATOR", "po@example.test"),
        ("PBS_REPORT_VIEWER", "rv@example.test"),
    ):
        h = headers_for(client, conn, seed, role, email, p)
        assert client.get(URL, headers=h).status_code == 403, role
        assert create(client, h, ["APPROVED"], in_hours(2)).status_code == 403, role
    rid = seed.one(
        "INSERT INTO roles (name, description) VALUES ('T_ELIG', 'test role') RETURNING id"
    )
    force_reserved(conn, rid, "eligibility:configure")
    h = headers_for(client, conn, seed, "T_ELIG", "el@example.test", p)
    assert client.get(URL, headers=h).status_code == 403
    assert create(client, h, ["APPROVED"], in_hours(2)).status_code == 403
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    vid = create(client, su, ["APPROVED"], in_hours(2)).json()["id"]
    assert client.delete(f"{URL}/versions/{vid}", headers=h).status_code == 403
    assert client.get(URL).status_code == 401


def test_a_future_version_is_scheduled_audited_and_can_be_cancelled_before_it_starts(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    r = create(client, h, ["LOCKED", "APPROVED"], in_hours(48))
    assert r.status_code == 201, r.text
    v = r.json()
    assert (v["version_no"], v["statuses"], v["state"], v["cancellable"]) == (
        2,
        ["APPROVED", "LOCKED"],
        "SCHEDULED",
        True,
    )
    assert audit_actions(conn, v["id"]) == ["eligibility_version.create"]
    assert client.delete(f"{URL}/versions/{v['id']}", headers=h).status_code == 204
    assert audit_actions(conn, v["id"]) == [
        "eligibility_version.create",
        "eligibility_version.cancel",
    ]
    baseline = client.get(URL, headers=h).json()["current"]["id"]
    r = client.delete(f"{URL}/versions/{baseline}", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "eligibility_version_in_force"


def test_draft_unknown_duplicate_past_conflicting_and_no_op_policies_are_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    for bad in (["DRAFT"], ["APPROVED", "DRAFT"], ["PENDING"], ["REJECTED"], [], "APPROVED"):
        assert create(client, h, bad, in_hours(2)).status_code == 422, bad
    r = create(client, h, ["APPROVED", "APPROVED"], in_hours(2))
    assert r.status_code == 422 and r.json()["error"]["code"] == "statuses_invalid"
    r = create(client, h, ["APPROVED"], in_hours(-1))
    assert r.status_code == 422 and r.json()["error"]["code"] == "effective_in_past"
    r = create(client, h, ["LOCKED", "CORRECTED", "APPROVED"], in_hours(2))
    assert r.status_code == 409 and r.json()["error"]["code"] == "nothing_to_change"
    assert (
        create(client, h, ["SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"], in_hours(3)).status_code
        == 201
    )
    r = create(client, h, ["APPROVED"], in_hours(2))
    assert r.status_code == 409 and r.json()["error"]["code"] == "effective_conflict"


def test_the_database_guards_the_table_without_the_api(conn: Connection) -> None:
    assert "immutable" in expect_db_error(
        conn, "UPDATE entry_eligibility_policy_versions SET reason = 'changed'"
    )
    assert "not taken effect" in expect_db_error(
        conn, "DELETE FROM entry_eligibility_policy_versions WHERE version_no = 1"
    )
    ins = (
        "INSERT INTO entry_eligibility_policy_versions (version_no, statuses, effective_from, reason) "
        "VALUES (2, CAST(:s AS text[]), :e, 'test row')"
    )
    future = datetime.now(UTC) + timedelta(days=2)
    for bad in (["DRAFT"], [], ["APPROVED", None], ["PENDING"]):
        assert "ck_eligibility_statuses" in expect_db_error(conn, ins, {"s": bad, "e": future}), bad
    assert "unique" in expect_db_error(conn, ins, {"s": ["APPROVED", "APPROVED"], "e": future})
    assert "in the future" in expect_db_error(
        conn, ins, {"s": ["APPROVED"], "e": datetime.now(UTC) - timedelta(hours=1)}
    )
    conn.execute(text(ins), {"s": ["APPROVED"], "e": future})  # a valid scheduled version 2
    later = (
        "INSERT INTO entry_eligibility_policy_versions (version_no, statuses, effective_from, reason) "
        "VALUES (3, ARRAY['LOCKED'], :e, 'test row')"
    )
    assert "after every existing" in expect_db_error(
        conn, later, {"e": future - timedelta(hours=1)}
    )
    assert (
        conn.execute(
            text("DELETE FROM entry_eligibility_policy_versions WHERE version_no = 2")
        ).rowcount
        == 1
    )  # not in force yet


# ---- reports and /meta ------------------------------------------------------------------------------------------------
def _entries(conn: Connection, seed: Seed) -> tuple[int, int]:
    p = seed.pbs(seed.zone("ZR"), "PR")
    a, b = seed.feeder(seed.grid("GR"), "FA"), seed.feeder(seed.grid("GR2"), "FB")
    u = seed.user("rep@example.test")
    for f, status in ((a, "APPROVED"), (b, "SUBMITTED")):
        asg = seed.assignment(f, p, "2020-01-01")
        conn.execute(
            text(
                "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, "
                "received_from_grid_mw, status) VALUES (:a, :f, :p, '2026-03-01', 5, :u, 10, :s)"
            ),
            {"a": asg, "f": f, "p": p, "u": u, "s": status},
        )
    return p, u


def test_reports_count_the_policy_in_force_and_say_which_version_and_whether_it_was_overridden(
    client: TestClient, conn: Connection, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    p, _ = _entries(conn, seed)
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    q = "/api/v1/reports/pbs?date_from=2026-03-01&date_to=2026-03-01&grain=HOURLY"

    def report(extra: str = "") -> dict:  # type: ignore[type-arg]
        r = client.get(q + extra, headers=h)
        assert r.status_code == 200, r.text
        return r.json()

    body = report()
    assert body["meta"]["statuses"] == ["APPROVED", "CORRECTED", "LOCKED"]
    assert (body["meta"]["eligibility_policy_version"], body["meta"]["statuses_overridden"]) == (
        1,
        False,
    )
    assert (
        float(body["items"][0]["received_from_grid_mw"]) == 10.0
    )  # the SUBMITTED entry is not counted
    same = report("&status=LOCKED&status=APPROVED&status=CORRECTED")  # the defaults sent explicitly
    assert same["meta"]["statuses_overridden"] is False
    other = report("&status=SUBMITTED&status=APPROVED")
    assert (
        other["meta"]["statuses_overridden"] is True
        and float(other["items"][0]["received_from_grid_mw"]) == 20.0
    )

    # a later policy (version 2: SUBMITTED counts too) is used once it is in force, and /meta follows it
    conn.execute(
        text(
            "INSERT INTO entry_eligibility_policy_versions (version_no, statuses, effective_from, reason) "
            "VALUES (2, ARRAY['SUBMITTED','APPROVED','CORRECTED','LOCKED'], :e, 'test: count submitted')"
        ),
        {"e": datetime.now(UTC) + timedelta(hours=1)},
    )
    assert report()["meta"]["eligibility_policy_version"] == 1  # not yet in force
    later = datetime.now(UTC) + timedelta(hours=2)
    monkeypatch.setattr("app.features.data_entry.service.server_now", lambda db: later)
    body = report()
    assert (body["meta"]["eligibility_policy_version"], body["meta"]["statuses_overridden"]) == (
        2,
        False,
    )
    assert float(body["items"][0]["received_from_grid_mw"]) == 20.0
    meta = client.get("/api/v1/meta", headers=h).json()
    assert meta["eligibility_policy_version"] == 2
    assert meta["report_default_statuses"] == ["SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"]


# ---- ML -------------------------------------------------------------------------------------------------------------
def test_a_new_target_without_statuses_gets_the_policy_in_force(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    body = {
        "name": "d02_default",
        "description": "Candidate definition for testing only",
        "source_semantics": "OPERATOR_ENTERED",
        "spec": {"type": "COLUMN", "column": "received_from_grid_mw"},
        "feeder_aggregation": "SUM",
    }
    r = client.post("/api/v1/forecasting/target-definitions", headers=h, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["eligible_statuses"] == ["APPROVED", "CORRECTED", "LOCKED"]
    explicit = client.post(
        "/api/v1/forecasting/target-definitions",
        headers=h,
        json={**body, "eligible_statuses": ["LOCKED"]},
    )
    assert explicit.status_code == 201 and explicit.json()["eligible_statuses"] == ["LOCKED"]


def test_a_training_run_records_the_policy_the_statuses_used_and_exclusions_per_status(
    seed: Seed, conn: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.features.forecasting import registry_service as reg

    settings = settings_with_tmp_artifacts()
    uid, su = superuser(conn, seed)
    pbs, feeder, assignment = pbs_with_feeder(seed, "D")
    end = datetime.now(ZoneInfo("Asia/Dhaka")).replace(
        minute=0, second=0, microsecond=0
    ) - timedelta(hours=1)
    idx = pd.date_range(end=end, periods=70 * 24, freq="h")
    values = make_series(days=70, seed=31).to_numpy()
    statuses = ["APPROVED"] * len(idx)
    for i in range(100, 105):
        statuses[i] = "SUBMITTED"  # PENDING in the register's words
    for i in range(200, 203):
        statuses[i] = "DRAFT"  # REJECTED = returned to DRAFT
    statuses[300] = "LOCKED"  # not eligible for this target
    rows = [
        dict(
            a=assignment, f=feeder, p=pbs, d=ts.date(), h=ts.hour, u=uid, v=round(float(v), 3), s=s
        )
        for ts, v, s in zip(idx, values, statuses, strict=True)
    ]
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, "
            "entered_by, received_from_grid_mw, status) VALUES (:a, :f, :p, :d, :h, :u, :v, :s)"
        ),
        rows,
    )
    target = approved_target(seed, uid)  # eligible: APPROVED only
    declare_holiday_coverage(conn)

    with S(conn) as db:
        run_id = reg.request_training(
            db,
            CTX,
            su,
            settings,
            target_definition_id=target,
            pbs_id=None,
            feeder_id=feeder,
            eval_overrides=OVERRIDES,
        ).id
    # version 2 is scheduled; a database clock that has already passed it must NOT change what this extraction (as_of = the
    # worker's extraction instant, still under version 1) records
    conn.execute(
        text(
            "INSERT INTO entry_eligibility_policy_versions (version_no, statuses, effective_from, reason) "
            "VALUES (2, ARRAY['LOCKED'], :e, 'test: later policy')"
        ),
        {"e": datetime.now(UTC) + timedelta(hours=1)},
    )
    monkeypatch.setattr(
        "app.features.data_entry.service.server_now",
        lambda db: datetime.now(UTC) + timedelta(hours=2),
    )
    assert process_one(sf(conn), "w-train", settings, [JobType.TRAIN], heartbeat=False) is True
    status, policy, error, d_from, d_to = conn.execute(
        text(
            "SELECT status, dataset_policy, error, date_from, date_to FROM ml_training_runs WHERE id = :r"
        ),
        {"r": run_id},
    ).one()
    assert status == "SUCCEEDED", error
    assert policy["eligibility_policy_version"] == 1 and policy["policy_statuses"] == [
        "APPROVED",
        "CORRECTED",
        "LOCKED",
    ]
    assert (
        policy["eligible_statuses_used"] == ["APPROVED"] and policy["differs_from_policy"] is True
    )
    assert policy["excluded_by_status"] == {"DRAFT": 3, "SUBMITTED": 5, "LOCKED": 1}
    assert (
        policy["entries_considered"] == sum(d_from <= ts.date() <= d_to for ts in idx)
        and policy["extracted_at"]
    )
    assert all(
        d_from <= idx[i].date() <= d_to for i in (100, 202, 300)
    )  # the marked hours lie inside the run's range
    audits = dict(
        conn.execute(
            text(
                "SELECT action, new_values FROM audit_logs WHERE entity_type = 'ml_training_run' "
                "AND entity_id = :r"
            ),
            {"r": str(run_id)},
        ).all()
    )
    assert audits["training.dataset_extracted"]["excluded_by_status"] == {
        "DRAFT": 3,
        "SUBMITTED": 5,
        "LOCKED": 1,
    }
    assert audits["model.train_completed"]["dataset_policy"]["eligibility_policy_version"] == 1
