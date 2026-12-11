"""Schedule administration API (Task 5) against REAL PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise).

STATUS WHEN WRITTEN: NOT RUN. This sandbox had no PostgreSQL, FastAPI, SQLAlchemy or pydantic, so neither the API code nor
these tests have ever been executed. Expect first-run fixes. The static counterparts that did run are
tests/unit/test_schedule_rules.py and tests/unit/test_schedule_admin_wiring.py.
Band ranges are FIXTURES, not business values.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed, expect_db_error
from tests.integration.helpers import PW, force_reserved, login, make_user

BASE = "/api/v1"
TODAY = datetime.now(ZoneInfo("Asia/Dhaka")).date()
TOMORROW = TODAY + timedelta(days=1)
APPROVED = {
    "timezone": "Asia/Dhaka",
    "day_start": "00:00",
    "period_minutes": 60,
    "period_convention": "BEGINNING",
    "grace_minutes": 15,
    "late_entry_policy": "ALLOW_REASON",
}
FULL_DAY = [
    {
        "day_type": "NORMAL",
        "category": "SUPER_OFF_PEAK",
        "start_minute": 1380,
        "duration_minutes": 420,
    },  # crosses midnight
    {"day_type": "NORMAL", "category": "OFF_PEAK", "start_minute": 360, "duration_minutes": 660},
    {"day_type": "NORMAL", "category": "PEAK", "start_minute": 1020, "duration_minutes": 360},
]


def hdr(client: TestClient, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email, PW).json()['access_token']}"}


def sup(client: TestClient, conn: Connection, seed: Seed) -> dict[str, str]:
    make_user(conn, seed, "super@example.test", "SUPER_ADMIN")
    return hdr(client, "super@example.test")


def audit_actions(conn: Connection, entity_type: str, entity_id: int) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            text(
                "SELECT action FROM audit_logs WHERE entity_type = :t AND entity_id = :i ORDER BY id"
            ),
            {"t": entity_type, "i": str(entity_id)},
        )
    ]


def std_version(client: TestClient, h: dict[str, str]) -> int:
    page = client.get(f"{BASE}/operational-schedules", headers=h).json()
    std = next(s for s in page["items"] if s["schedule_key"] == "STANDARD-60-BEGINNING")
    return std["versions"][0]["id"]


# ---- authority -----------------------------------------------------------------------------------------------------------------
def test_only_the_super_admin_may_use_the_schedule_endpoints(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    p = seed.pbs(seed.zone())
    for email, role in (
        ("a@example.test", "PBS_ADMIN"),
        ("o@example.test", "PBS_OPERATOR"),
        ("v@example.test", "PBS_REPORT_VIEWER"),
    ):
        make_user(conn, seed, email, role, p)
    h_super = sup(client, conn, seed)
    for path in (
        "/operational-schedules",
        "/pbs-operational-assignments",
        "/tou-schedules",
        "/tou-holidays",
        "/pbs-tou-assignments",
    ):
        assert client.get(f"{BASE}{path}").status_code == 401, path
        for email in ("a@example.test", "o@example.test", "v@example.test"):
            assert client.get(f"{BASE}{path}", headers=hdr(client, email)).status_code == 403, (
                path,
                email,
            )
        assert client.get(f"{BASE}{path}", headers=h_super).status_code == 200, path
    assert (
        client.post(
            f"{BASE}/operational-schedules",
            headers=hdr(client, "a@example.test"),
            json={"schedule_key": "X"},
        ).status_code
        == 403
    )


def test_a_custom_role_holding_the_manage_permission_is_still_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    role_id = seed.one("INSERT INTO roles (name) VALUES ('CUSTOM_SCHEDULER') RETURNING id")
    force_reserved(conn, role_id, "schedules:read", "schedules:manage")
    make_user(conn, seed, "c@example.test", "CUSTOM_SCHEDULER")
    h = hdr(client, "c@example.test")
    assert (
        client.get(f"{BASE}/operational-schedules", headers=h).status_code == 403
    )  # R1: schedules:read is reserved too
    assert (
        client.post(
            f"{BASE}/operational-schedules", headers=h, json={"schedule_key": "NOPE"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{BASE}/tou-holidays", headers=h, json={"holiday_date": "2027-01-01", "name": "x"}
        ).status_code
        == 403
    )


# ---- operational schedules and versions ------------------------------------------------------------------------------------------
def test_the_standard_schedule_is_listed_with_its_approved_profile(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    std = next(
        s
        for s in client.get(f"{BASE}/operational-schedules", headers=h).json()["items"]
        if s["schedule_key"] == "STANDARD-60-BEGINNING"
    )
    v = std["versions"][0]
    assert (
        v["version_no"],
        v["timezone"],
        v["day_start"],
        v["period_minutes"],
        v["period_convention"],
        v["grace_minutes"],
        v["late_entry_policy"],
    ) == (1, "Asia/Dhaka", "00:00", 60, "BEGINNING", 15, "ALLOW_REASON")


def test_create_schedule_and_version_with_audit_and_unsupported_profiles_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    r = client.post(
        f"{BASE}/operational-schedules",
        headers=h,
        json={"schedule_key": "PILOT", "description": "d"},
    )
    assert r.status_code == 201 and r.json()["versions"] == []
    sid = r.json()["id"]
    assert (
        client.post(
            f"{BASE}/operational-schedules", headers=h, json={"schedule_key": "PILOT"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{BASE}/operational-schedules", headers=h, json={"schedule_key": "   "}
        ).status_code
        == 422
    )
    v = client.post(f"{BASE}/operational-schedules/{sid}/versions", headers=h, json=APPROVED)
    assert v.status_code == 201 and v.json()["version_no"] == 1 and v.json()["day_start"] == "00:00"
    assert (
        client.post(
            f"{BASE}/operational-schedules/{sid}/versions", headers=h, json=APPROVED
        ).json()["version_no"]
        == 2
    )
    for override in (
        {"period_minutes": 45},
        {"day_start": "19:30"},
        {"day_start": "06:15", "period_minutes": 30},
        {"grace_minutes": 10},
        {"timezone": "UTC"},
    ):
        bad = client.post(
            f"{BASE}/operational-schedules/{sid}/versions", headers=h, json={**APPROVED, **override}
        )
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "profile_not_supported", (
            override
        )
    # GATE-1 (stage 10f): a 06:00 / 30-minute / hour-ending profile is a valid new version
    gate = client.post(
        f"{BASE}/operational-schedules/{sid}/versions",
        headers=h,
        json={
            **APPROVED,
            "day_start": "06:00",
            "period_minutes": 30,
            "period_convention": "ENDING",
        },
    )
    assert gate.status_code == 201, gate.text
    assert (
        gate.json()["day_start"],
        gate.json()["period_minutes"],
        gate.json()["period_convention"],
    ) == ("06:00", 30, "ENDING")
    assert (
        client.post(
            f"{BASE}/operational-schedules/999999/versions", headers=h, json=APPROVED
        ).status_code
        == 404
    )
    assert audit_actions(conn, "operational_schedule", sid) == ["schedule.create"]
    assert audit_actions(conn, "operational_schedule_version", v.json()["id"]) == [
        "schedule_version.create"
    ]


# ---- operational PBS assignments --------------------------------------------------------------------------------------------------
def test_assignments_must_start_after_today_and_cannot_overlap(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    p = seed.pbs(seed.zone())
    v = std_version(client, h)
    url = f"{BASE}/pbs-operational-assignments"
    assert (
        client.post(
            url,
            headers=h,
            json={"pbs_id": p, "schedule_version_id": v, "effective_from": TODAY.isoformat()},
        ).json()["error"]["code"]
        == "assignment_backdated"
    )
    r = client.post(
        url,
        headers=h,
        json={
            "pbs_id": p,
            "schedule_version_id": v,
            "effective_from": TOMORROW.isoformat(),
            "effective_to": (TOMORROW + timedelta(days=29)).isoformat(),
        },
    )
    assert r.status_code == 201 and r.json()["pbs_id"] == p
    overlap = client.post(
        url,
        headers=h,
        json={
            "pbs_id": p,
            "schedule_version_id": v,
            "effective_from": (TOMORROW + timedelta(days=29)).isoformat(),
        },
    )
    assert overlap.status_code == 409 and overlap.json()["error"]["code"] == "assignment_overlap"
    adjacent = client.post(
        url,
        headers=h,
        json={
            "pbs_id": p,
            "schedule_version_id": v,
            "effective_from": (TOMORROW + timedelta(days=30)).isoformat(),
        },
    )
    assert adjacent.status_code == 201  # starts the day after the first one ends
    listed = client.get(f"{url}?pbs_id={p}", headers=h).json()
    assert [i["effective_from"] for i in listed["items"]] == [
        TOMORROW.isoformat(),
        (TOMORROW + timedelta(days=30)).isoformat(),
    ]
    assert (
        client.get(
            f"{url}?pbs_id={p}&as_of={(TOMORROW + timedelta(days=40)).isoformat()}", headers=h
        ).json()["total"]
        == 1
    )
    assert (
        client.post(
            url,
            headers=h,
            json={
                "pbs_id": 999999,
                "schedule_version_id": v,
                "effective_from": TOMORROW.isoformat(),
            },
        ).status_code
        == 404
    )
    assert (
        client.post(
            url,
            headers=h,
            json={
                "pbs_id": p,
                "schedule_version_id": v,
                "effective_from": "2030-02-02",
                "effective_to": "2030-02-01",
            },
        ).status_code
        == 422
    )
    assert audit_actions(conn, "pbs_operational_schedule_assignment", r.json()["id"]) == [
        "schedule_assignment.create"
    ]


def test_the_first_assignment_of_a_pbs_without_entries_may_start_from_its_earliest_feeder_date(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    p = seed.pbs(seed.zone())
    seed.assignment(seed.feeder(seed.grid()), p, "2026-01-15")
    v = std_version(client, h)
    url = f"{BASE}/pbs-operational-assignments"
    assert (
        client.post(
            url,
            headers=h,
            json={"pbs_id": p, "schedule_version_id": v, "effective_from": "2026-01-14"},
        ).status_code
        == 409
    )  # before the floor
    ok = client.post(
        url, headers=h, json={"pbs_id": p, "schedule_version_id": v, "effective_from": "2026-01-15"}
    )
    assert ok.status_code == 201
    started = client.delete(
        f"{url}/{ok.json()['id']}", headers=h
    )  # it has started: history, not deletable
    assert started.status_code == 409 and started.json()["error"]["code"] == "schedule_in_use"


def test_a_pbs_with_entries_gets_no_backdating_exception(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    p = seed.pbs(seed.zone())
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2026-01-01")
    seed.entry(a, f, p, seed.user(), date="2026-01-15", hour=3)
    r = client.post(
        f"{BASE}/pbs-operational-assignments",
        headers=h,
        json={
            "pbs_id": p,
            "schedule_version_id": std_version(client, h),
            "effective_from": "2026-01-01",
        },
    )
    assert (
        r.status_code == 409 and r.json()["error"]["code"] == "assignment_backdated"
    )  # open decision U-15


def test_change_ends_the_current_assignment_the_day_before_in_one_transaction(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    p = seed.pbs(seed.zone())
    sid = client.post(
        f"{BASE}/operational-schedules", headers=h, json={"schedule_key": "S2"}
    ).json()["id"]
    v2 = client.post(
        f"{BASE}/operational-schedules/{sid}/versions", headers=h, json=APPROVED
    ).json()["id"]
    v1 = std_version(client, h)
    url = f"{BASE}/pbs-operational-assignments"
    first = client.post(
        url,
        headers=h,
        json={"pbs_id": p, "schedule_version_id": v1, "effective_from": TOMORROW.isoformat()},
    ).json()
    switch = TOMORROW + timedelta(days=10)
    body = {
        "pbs_id": p,
        "schedule_version_id": v2,
        "effective_from": switch.isoformat(),
        "reason": "move to the pilot schedule",
    }
    changed = client.post(f"{url}/change", headers=h, json=body)
    assert (
        changed.status_code == 201
        and changed.json()["effective_from"] == switch.isoformat()
        and changed.json()["effective_to"] is None
    )
    items = client.get(f"{url}?pbs_id={p}", headers=h).json()["items"]
    assert [(i["schedule_version_id"], i["effective_to"]) for i in items] == [
        (v1, (switch - timedelta(days=1)).isoformat()),
        (v2, None),
    ]
    assert (
        client.post(
            f"{url}/change",
            headers=h,
            json={**body, "effective_from": (switch + timedelta(days=5)).isoformat()},
        ).json()["error"]["code"]
        == "nothing_to_change"
    )
    assert (
        client.post(
            f"{url}/change", headers=h, json={**body, "effective_from": TODAY.isoformat()}
        ).json()["error"]["code"]
        == "assignment_backdated"
    )
    assert (
        client.post(f"{url}/change", headers=h, json={**body, "reason": "x"}).status_code == 422
    )  # a reason of 3+ characters is required
    assert audit_actions(conn, "pbs", p) == ["schedule_assignment.change"]
    assert first["id"] != changed.json()["id"]


def test_assign_missing_is_an_explicit_per_pbs_action(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    z = seed.zone()
    p1, p2 = seed.pbs(z, "M1"), seed.pbs(z, "M2")
    g = seed.grid()
    f = seed.feeder(g)
    u = seed.user()
    a = seed.assignment(f, p2, "2026-01-01")
    seed.entry(a, f, p2, u, date="2026-01-15", hour=3)  # p2 has entries
    url = f"{BASE}/pbs-operational-assignments/assign-missing"
    ok = client.post(
        url,
        headers=h,
        json={
            "schedule_version_id": std_version(client, h),
            "effective_from": TOMORROW.isoformat(),
        },
    )
    assert ok.status_code == 200
    by_pbs = {r["pbs_id"]: r for r in ok.json()}
    assert (
        by_pbs[p1]["outcome"] == "CREATED" and by_pbs[p2]["outcome"] == "CREATED"
    )  # tomorrow is fine for both
    again = client.post(
        url,
        headers=h,
        json={
            "schedule_version_id": std_version(client, h),
            "effective_from": TOMORROW.isoformat(),
        },
    )
    assert p1 not in {r["pbs_id"] for r in again.json()} and p2 not in {
        r["pbs_id"] for r in again.json()
    }  # nothing is assigned twice
    p3 = seed.pbs(z, "M3")
    f3 = seed.feeder(g, "F3")
    a3 = seed.assignment(f3, p3, "2026-01-01")
    seed.entry(a3, f3, p3, u, date="2026-01-16", hour=3)
    today_try = client.post(
        url,
        headers=h,
        json={"schedule_version_id": std_version(client, h), "effective_from": TODAY.isoformat()},
    ).json()
    skipped = next(r for r in today_try if r["pbs_id"] == p3)
    assert skipped["outcome"] == "SKIPPED" and skipped["code"] == "assignment_backdated"


def test_only_a_future_assignment_can_be_deleted_and_it_is_audited(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    p = seed.pbs(seed.zone())
    made = client.post(
        f"{BASE}/pbs-operational-assignments",
        headers=h,
        json={
            "pbs_id": p,
            "schedule_version_id": std_version(client, h),
            "effective_from": TOMORROW.isoformat(),
        },
    ).json()
    assert (
        client.delete(f"{BASE}/pbs-operational-assignments/{made['id']}", headers=h).status_code
        == 204
    )
    assert (
        client.get(f"{BASE}/pbs-operational-assignments?pbs_id={p}", headers=h).json()["total"] == 0
    )
    assert audit_actions(conn, "pbs_operational_schedule_assignment", made["id"]) == [
        "schedule_assignment.create",
        "schedule_assignment.delete",
    ]
    assert (
        client.delete(f"{BASE}/pbs-operational-assignments/{made['id']}", headers=h).status_code
        == 404
    )


# ---- TOU schedules -------------------------------------------------------------------------------------------------------------------
def test_tou_draft_validate_activate_retire_lifecycle(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    partial = client.post(
        f"{BASE}/tou-schedules", headers=h, json={"schedule_key": "TOU-A", "bands": FULL_DAY[:2]}
    )
    assert (
        partial.status_code == 201
        and partial.json()["status"] == "DRAFT"
        and len(partial.json()["bands"]) == 2
    )
    vid = partial.json()["id"]
    check = client.post(f"{BASE}/tou-schedule-versions/{vid}/validate", headers=h).json()
    assert check["valid"] is False and check["problems"][0]["kind"] == "GAP"
    refused = client.post(f"{BASE}/tou-schedule-versions/{vid}/activate", headers=h)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "tou_coverage_invalid"
    replaced = client.put(
        f"{BASE}/tou-schedule-versions/{vid}/bands", headers=h, json={"bands": FULL_DAY}
    )
    assert replaced.status_code == 200 and len(replaced.json()["bands"]) == 3
    assert client.post(f"{BASE}/tou-schedule-versions/{vid}/validate", headers=h).json() == {
        "valid": True,
        "problems": [],
    }
    active = client.post(f"{BASE}/tou-schedule-versions/{vid}/activate", headers=h)
    assert (
        active.status_code == 200
        and active.json()["status"] == "ACTIVE"
        and active.json()["activated_at"] is not None
    )
    for call in (
        lambda: client.put(
            f"{BASE}/tou-schedule-versions/{vid}/bands", headers=h, json={"bands": FULL_DAY}
        ),
        lambda: client.post(f"{BASE}/tou-schedule-versions/{vid}/activate", headers=h),
    ):
        r = call()
        assert (
            r.status_code == 409 and r.json()["error"]["code"] == "tou_version_not_draft"
        )  # an ACTIVE version is frozen
    assert (
        client.post(f"{BASE}/tou-schedule-versions/{vid}/retire", headers=h).json()["status"]
        == "RETIRED"
    )
    assert (
        client.post(f"{BASE}/tou-schedule-versions/{vid}/retire", headers=h).json()["error"]["code"]
        == "tou_version_not_active"
    )
    assert audit_actions(conn, "tou_schedule_version", vid) == [
        "tou.bands_replace",
        "tou.activate",
        "tou.retire",
    ]


def test_tou_band_structure_and_new_versions(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    dup = client.post(
        f"{BASE}/tou-schedules",
        headers=h,
        json={"schedule_key": "TOU-D", "bands": [FULL_DAY[0], {**FULL_DAY[0], "category": "PEAK"}]},
    )
    assert dup.status_code == 422 and dup.json()["error"]["code"] == "tou_coverage_invalid"
    assert (
        client.post(
            f"{BASE}/tou-schedules",
            headers=h,
            json={"schedule_key": "TOU-E", "bands": [{**FULL_DAY[0], "start_minute": 1440}]},
        ).status_code
        == 422
    )
    made = client.post(f"{BASE}/tou-schedules", headers=h, json={"schedule_key": "TOU-V"}).json()
    sched = client.get(f"{BASE}/tou-schedules", headers=h).json()["items"]
    sid = next(s["id"] for s in sched if s["schedule_key"] == "TOU-V")
    v2 = client.post(f"{BASE}/tou-schedules/{sid}/versions", headers=h, json={"bands": FULL_DAY})
    assert v2.status_code == 201 and v2.json()["version_no"] == 2 and made["version_no"] == 1
    detail = client.get(f"{BASE}/tou-schedules/{sid}", headers=h).json()
    assert [v["version_no"] for v in detail["versions"]] == [1, 2]
    assert (
        client.get(f"{BASE}/tou-schedule-versions/{v2.json()['id']}", headers=h).json()["bands"][0][
            "day_type"
        ]
        == "NORMAL"
    )
    assert client.get(f"{BASE}/tou-schedules/999999", headers=h).status_code == 404


def test_only_an_active_tou_version_can_be_assigned_and_assignments_follow_the_date_rules(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    p = seed.pbs(seed.zone())
    draft = client.post(
        f"{BASE}/tou-schedules", headers=h, json={"schedule_key": "TOU-P", "bands": FULL_DAY}
    ).json()["id"]
    url = f"{BASE}/pbs-tou-assignments"
    refused = client.post(
        url,
        headers=h,
        json={
            "pbs_id": p,
            "tou_schedule_version_id": draft,
            "effective_from": TOMORROW.isoformat(),
        },
    )
    assert (
        refused.status_code == 409 and refused.json()["error"]["code"] == "tou_version_not_active"
    )
    client.post(f"{BASE}/tou-schedule-versions/{draft}/activate", headers=h)
    yesterday = (
        TODAY - timedelta(days=1)
    )  # U-15: the first assignment may start today; yesterday is still refused (this PBS has no feeder, so no backdating floor)
    assert (
        client.post(
            url,
            headers=h,
            json={
                "pbs_id": p,
                "tou_schedule_version_id": draft,
                "effective_from": yesterday.isoformat(),
            },
        ).json()["error"]["code"]
        == "assignment_backdated"
    )
    ok = client.post(
        url,
        headers=h,
        json={
            "pbs_id": p,
            "tou_schedule_version_id": draft,
            "effective_from": TOMORROW.isoformat(),
        },
    )
    assert ok.status_code == 201
    assert (
        client.post(
            url,
            headers=h,
            json={
                "pbs_id": p,
                "tou_schedule_version_id": draft,
                "effective_from": TOMORROW.isoformat(),
            },
        ).json()["error"]["code"]
        == "assignment_overlap"
    )
    assert (
        client.delete(f"{url}/{ok.json()['id']}", headers=h).status_code == 422
    )  # U-12: a reason is required
    assert (
        client.delete(
            f"{url}/{ok.json()['id']}?reason=entered for the wrong PBS", headers=h
        ).status_code
        == 204
    )


# ---- holiday calendar ----------------------------------------------------------------------------------------------------------------------
def test_holiday_calendar_is_append_only_with_revoke(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    url = f"{BASE}/tou-holidays"
    first = client.post(
        url,
        headers=h,
        json={"holiday_date": "2099-02-21", "name": "Language Martyrs' Day", "reason": "national"},
    )
    assert first.status_code == 201 and first.json()["revoked_at"] is None
    dup = client.post(url, headers=h, json={"holiday_date": "2099-02-21", "name": "again"})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "holiday_exists"
    hid = first.json()["id"]
    assert client.post(f"{url}/{hid}/revoke", headers=h, json={"reason": "x"}).status_code == 422
    revoked = client.post(f"{url}/{hid}/revoke", headers=h, json={"reason": "declared in error"})
    assert (
        revoked.status_code == 200
        and revoked.json()["revoked_at"] is not None
        and revoked.json()["revoke_reason"] == "declared in error"
    )
    assert (
        client.post(f"{url}/{hid}/revoke", headers=h, json={"reason": "again please"}).json()[
            "error"
        ]["code"]
        == "holiday_already_revoked"
    )
    assert (
        client.get(f"{url}?year=2099", headers=h).json()["total"] == 0
    )  # revoked entries are hidden by default
    assert client.get(f"{url}?year=2099&include_revoked=true", headers=h).json()["total"] == 1
    assert (
        client.post(
            url, headers=h, json={"holiday_date": "2099-02-21", "name": "re-added"}
        ).status_code
        == 201
    )  # allowed after a revoke
    assert client.get(f"{url}?year=2098&include_revoked=true", headers=h).json()["total"] == 0
    assert audit_actions(conn, "tou_holiday", hid) == ["holiday.add", "holiday.revoke"]
    assert client.delete(f"{url}/{hid}", headers=h).status_code in (
        404,
        405,
    )  # there is no delete route


# ---- U-15 (amended 2026-12-03): the FIRST TOU assignment may start today even when the PBS already has entries ----------------
def active_tou_version(client: TestClient, h: dict[str, str], key: str) -> int:
    vid = client.post(
        f"{BASE}/tou-schedules", headers=h, json={"schedule_key": key, "bands": FULL_DAY}
    ).json()["id"]
    assert client.post(f"{BASE}/tou-schedule-versions/{vid}/activate", headers=h).status_code == 200
    return vid


def entry_rows(conn: Connection) -> list[tuple]:  # type: ignore[type-arg]
    return [tuple(r) for r in conn.execute(text("SELECT * FROM hourly_power_entries ORDER BY id"))]


def test_the_first_tou_assignment_may_start_today_even_with_entries_and_changes_no_entry(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v = active_tou_version(client, h, "TOU-U15A")
    p = seed.pbs(seed.zone())
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2026-01-01")
    seed.entry(a, f, p, seed.user(), date="2026-01-15", hour=3)
    before = entry_rows(conn)
    r = client.post(
        f"{BASE}/pbs-tou-assignments",
        headers=h,
        json={"pbs_id": p, "tou_schedule_version_id": v, "effective_from": TODAY.isoformat()},
    )
    assert r.status_code == 201, r.text
    assert entry_rows(conn) == before  # nothing historical is modified, backfilled or reclassified
    assert audit_actions(conn, "pbs_tou_schedule_assignment", r.json()["id"]) == [
        "tou_assignment.create"
    ]
    # the OPERATIONAL rule is unchanged: a first operational assignment with entries still cannot start today
    op = client.post(
        f"{BASE}/pbs-operational-assignments",
        headers=h,
        json={
            "pbs_id": p,
            "schedule_version_id": std_version(client, h),
            "effective_from": TODAY.isoformat(),
        },
    )
    assert op.status_code == 409 and op.json()["error"]["code"] == "assignment_backdated"


def test_a_pbs_with_any_earlier_tou_assignment_is_not_first_even_when_it_has_none_active(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v = active_tou_version(client, h, "TOU-U15B")
    p = seed.pbs(seed.zone())
    f = seed.feeder(seed.grid())
    seed.assignment(f, p, "2025-01-01")
    conn.execute(
        text(
            "INSERT INTO pbs_tou_schedule_assignments (pbs_id, tou_schedule_version_id, effective_from, effective_to) "
            "VALUES (:p, :v, '2025-01-01', '2025-06-30')"
        ),
        {"p": p, "v": v},
    )  # ended long ago: no active assignment
    url = f"{BASE}/pbs-tou-assignments"
    refused = client.post(
        url,
        headers=h,
        json={"pbs_id": p, "tou_schedule_version_id": v, "effective_from": TODAY.isoformat()},
    )
    assert (
        refused.status_code == 409 and refused.json()["error"]["code"] == "assignment_backdated"
    )  # not first: normal rule
    assert (
        client.post(
            url,
            headers=h,
            json={
                "pbs_id": p,
                "tou_schedule_version_id": v,
                "effective_from": TOMORROW.isoformat(),
            },
        ).status_code
        == 201
    )
    missing = client.post(
        f"{url}/assign-missing",
        headers=h,
        json={"tou_schedule_version_id": v, "effective_from": TOMORROW.isoformat()},
    )
    assert p not in {
        r["pbs_id"] for r in missing.json()
    }  # a PBS with any row is never offered as "missing"


def test_after_a_first_tou_assignment_starting_today_another_create_for_today_is_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v = active_tou_version(client, h, "TOU-U15C")
    p = seed.pbs(seed.zone())
    url = f"{BASE}/pbs-tou-assignments"
    assert (
        client.post(
            url,
            headers=h,
            json={"pbs_id": p, "tou_schedule_version_id": v, "effective_from": TODAY.isoformat()},
        ).status_code
        == 201
    )
    again = client.post(
        url,
        headers=h,
        json={"pbs_id": p, "tou_schedule_version_id": v, "effective_from": TODAY.isoformat()},
    )
    assert (
        again.status_code == 409 and again.json()["error"]["code"] == "assignment_backdated"
    )  # the privilege is for the first only


def test_assign_missing_for_tou_may_start_today_for_a_pbs_with_entries(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v = active_tou_version(client, h, "TOU-U15D")
    p = seed.pbs(seed.zone())
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2026-01-01")
    seed.entry(a, f, p, seed.user(), date="2026-01-15", hour=3)
    res = client.post(
        f"{BASE}/pbs-tou-assignments/assign-missing",
        headers=h,
        json={"tou_schedule_version_id": v, "effective_from": TODAY.isoformat()},
    ).json()
    assert next(r for r in res if r["pbs_id"] == p)["outcome"] == "CREATED"


# ---- B5 (U-9): the holiday calendar is versioned; retroactive changes need a reason --------------------------------------------------
def revisions(client: TestClient, h: dict[str, str]) -> list[dict]:  # type: ignore[type-arg]
    return client.get(f"{BASE}/tou-holidays/revisions?limit=100", headers=h).json()[
        "items"
    ]  # newest first


def test_every_add_and_revoke_gets_a_numbered_revision_and_the_calendar_can_be_read_as_of_any_of_them(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    url = f"{BASE}/tou-holidays"
    start = client.get(f"{url}/calendar", headers=h).json()["current_revision"]
    a = client.post(
        url, headers=h, json={"holiday_date": "2098-03-26", "name": "Independence Day"}
    ).json()
    b = client.post(
        url, headers=h, json={"holiday_date": "2098-12-16", "name": "Victory Day"}
    ).json()
    assert (
        client.post(
            f"{url}/{a['id']}/revoke", headers=h, json={"reason": "declared in error"}
        ).status_code
        == 200
    )
    revs = [r for r in revisions(client, h) if r["revision_no"] > start]
    assert [(r["revision_no"], r["action"], r["holiday_entry_id"]) for r in reversed(revs)] == [
        (start + 1, "ADD", a["id"]),
        (start + 2, "ADD", b["id"]),
        (start + 3, "REVOKE", a["id"]),
    ]
    assert all(r["retroactive"] is False for r in revs)  # 2098 is in the future
    cur = client.get(f"{url}/calendar", headers=h).json()
    assert cur["revision"] == cur["current_revision"] == start + 3 and cur["is_current"] is True
    assert [x["holiday_date"] for x in cur["holidays"] if x["holiday_date"].startswith("2098")] == [
        "2098-12-16"
    ]
    old = client.get(
        f"{url}/calendar?revision={start + 2}", headers=h
    ).json()  # both holidays: before the revoke
    assert old["is_current"] is False
    assert [x["holiday_date"] for x in old["holidays"] if x["holiday_date"].startswith("2098")] == [
        "2098-03-26",
        "2098-12-16",
    ]
    assert (
        client.get(f"{url}/calendar?revision={start + 1}", headers=h).json()["revision"]
        == start + 1
    )
    assert (
        client.get(f"{url}/calendar?revision={start + 4}", headers=h).status_code == 404
    )  # beyond the latest
    assert client.get(f"{url}/calendar?revision=-1", headers=h).status_code == 422


def test_a_retroactive_change_needs_an_explicit_reason_and_is_flagged_in_the_log_and_the_audit(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    url = f"{BASE}/tou-holidays"
    before = len(revisions(client, h))
    refused = client.post(
        url, headers=h, json={"holiday_date": "2020-02-21", "name": "Language Martyrs' Day"}
    )
    assert (
        refused.status_code == 422
        and refused.json()["error"]["code"] == "retroactive_reason_required"
    )
    blank = client.post(
        url,
        headers=h,
        json={"holiday_date": "2020-02-21", "name": "Language Martyrs' Day", "reason": "   "},
    )
    assert (
        blank.status_code == 422 and blank.json()["error"]["code"] == "retroactive_reason_required"
    )
    assert len(revisions(client, h)) == before  # a refused change leaves no revision
    ok = client.post(
        url,
        headers=h,
        json={
            "holiday_date": "2020-02-21",
            "name": "Language Martyrs' Day",
            "reason": "gazette 14/2020",
        },
    )
    assert ok.status_code == 201, ok.text
    latest = revisions(client, h)[0]
    assert (latest["action"], latest["retroactive"], latest["reason"]) == (
        "ADD",
        True,
        "gazette 14/2020",
    )
    revoked = client.post(
        f"{url}/{ok.json()['id']}/revoke", headers=h, json={"reason": "gazette withdrawn"}
    )
    assert revoked.status_code == 200
    assert (revisions(client, h)[0]["action"], revisions(client, h)[0]["retroactive"]) == (
        "REVOKE",
        True,
    )
    new_values = conn.execute(
        text(
            "SELECT new_values FROM audit_logs WHERE entity_type = 'tou_holiday' AND entity_id = :i "
            "AND action = 'holiday.add'"
        ),
        {"i": str(ok.json()["id"])},
    ).scalar_one()
    assert new_values["retroactive"] is True


def test_the_database_records_every_change_even_one_made_without_the_api_and_the_log_is_append_only(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    start = client.get(f"{BASE}/tou-holidays/calendar", headers=h).json()["current_revision"]
    hid = conn.execute(
        text(
            "INSERT INTO tou_holiday_calendar_entries (holiday_date, name) VALUES ('2097-01-01', 'direct') RETURNING id"
        )
    ).scalar_one()
    row = conn.execute(
        text(
            "SELECT revision_no, action, retroactive, reason FROM tou_holiday_calendar_revisions WHERE holiday_entry_id = :i"
        ),
        {"i": hid},
    ).one()
    assert tuple(row) == (start + 1, "ADD", False, None)
    conn.execute(
        text(
            "UPDATE tou_holiday_calendar_entries SET revoked_at = now(), revoke_reason = 'test' WHERE id = :i"
        ),
        {"i": hid},
    )
    assert (
        conn.execute(
            text("SELECT count(*) FROM tou_holiday_calendar_revisions WHERE holiday_entry_id = :i"),
            {"i": hid},
        ).scalar_one()
        == 2
    )
    assert "append-only" in expect_db_error(
        conn, "UPDATE tou_holiday_calendar_revisions SET reason = 'x'"
    )
    assert "append-only" in expect_db_error(conn, "DELETE FROM tou_holiday_calendar_revisions")
    assert "append-only" in expect_db_error(conn, "TRUNCATE tou_holiday_calendar_revisions")
    assert "uq_holiday_revision_event" in expect_db_error(
        conn,
        "INSERT INTO tou_holiday_calendar_revisions (revision_no, action, holiday_entry_id, holiday_date) "
        "VALUES (999999, 'ADD', :i, '2097-01-01')".replace(":i", str(hid)),
    )


def test_only_schedules_readers_can_see_the_calendar_log(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa = seed.pbs(seed.zone("ZA"), "PA")
    make_user(conn, seed, "ad@example.test", "PBS_ADMIN", pa)
    h = {"Authorization": f"Bearer {login(client, 'ad@example.test', PW).json()['access_token']}"}
    assert client.get(f"{BASE}/tou-holidays/revisions", headers=h).status_code == 403
    assert client.get(f"{BASE}/tou-holidays/calendar", headers=h).status_code == 403
    assert client.get(f"{BASE}/tou-holidays/calendar").status_code == 401


# ---- B7 (U-12): the assignment history is written by the database and records who, when and why -------------------------------------
def history(client: TestClient, h: dict[str, str], **q: object) -> list[dict]:  # type: ignore[type-arg]
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    return client.get(f"{BASE}/pbs-tou-assignments/history?limit=100&{qs}", headers=h).json()[
        "items"
    ]  # newest first


def test_create_change_and_cancel_each_leave_a_history_row_with_actor_time_and_reason(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v1 = active_tou_version(client, h, "TOU-U12A")
    v2 = active_tou_version(client, h, "TOU-U12B")
    p = seed.pbs(seed.zone())
    url = f"{BASE}/pbs-tou-assignments"
    far = (TODAY + timedelta(days=400)).isoformat()
    first = client.post(
        url,
        headers=h,
        json={
            "pbs_id": p,
            "tou_schedule_version_id": v1,
            "effective_from": TODAY.isoformat(),
            "reason": "initial rollout",
        },
    ).json()
    changed = client.post(
        f"{url}/change",
        headers=h,
        json={
            "pbs_id": p,
            "tou_schedule_version_id": v2,
            "effective_from": far,
            "reason": "new tariff order",
        },
    )
    assert changed.status_code == 201, changed.text
    second = changed.json()
    rows = list(reversed(history(client, h, pbs_id=p)))  # oldest first
    assert [(r["assignment_id"], r["event"]) for r in rows] == [
        (first["id"], "CREATED"),
        (first["id"], "ENDED"),
        (second["id"], "CREATED"),
    ]
    assert (
        rows[0]["reason"] == "initial rollout"
        and rows[1]["reason"] == rows[2]["reason"] == "new tariff order"
    )
    assert (
        rows[1]["previous_effective_to"] is None and rows[1]["effective_to"] is not None
    )  # the old assignment got an end date
    assert len({r["changed_by"] for r in rows}) == 1 and rows[0]["changed_by"] is not None
    gone = client.delete(f"{url}/{second['id']}?reason=tariff order withdrawn", headers=h)
    assert gone.status_code == 204, gone.text
    last = history(client, h, assignment_id=second["id"])[0]
    assert (last["event"], last["reason"], last["revision_no"]) == (
        "CANCELLED",
        "tariff order withdrawn",
        2,
    )
    assert (
        last["changed_by"] == rows[0]["changed_by"]
    )  # the person who deleted, not the previous editor
    assert (
        client.get(f"{url}?pbs_id={p}", headers=h).json()["total"] == 1
    )  # the cancelled one is gone from the live table only


def test_the_database_records_a_change_even_when_the_api_is_bypassed_and_the_history_is_append_only(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v = active_tou_version(client, h, "TOU-U12C")
    p = seed.pbs(seed.zone())
    aid = conn.execute(
        text(
            "INSERT INTO pbs_tou_schedule_assignments (pbs_id, tou_schedule_version_id, effective_from) "
            "VALUES (:p, :v, '2099-01-01') RETURNING id"
        ),
        {"p": p, "v": v},
    ).scalar_one()
    conn.execute(
        text("UPDATE pbs_tou_schedule_assignments SET effective_to = '2099-12-31' WHERE id = :i"),
        {"i": aid},
    )
    events = [
        r[0]
        for r in conn.execute(
            text(
                "SELECT event FROM pbs_tou_assignment_history WHERE assignment_id = :i ORDER BY revision_no"
            ),
            {"i": aid},
        )
    ]
    assert events == ["CREATED", "ENDED"]
    conn.execute(
        text("UPDATE pbs_tou_schedule_assignments SET updated_at = now() WHERE id = :i"), {"i": aid}
    )  # a touch is not a change
    assert (
        conn.execute(
            text("SELECT count(*) FROM pbs_tou_assignment_history WHERE assignment_id = :i"),
            {"i": aid},
        ).scalar_one()
        == 2
    )
    assert "append-only" in expect_db_error(
        conn, "UPDATE pbs_tou_assignment_history SET reason = 'x'"
    )
    assert "append-only" in expect_db_error(conn, "DELETE FROM pbs_tou_assignment_history")
    assert "append-only" in expect_db_error(conn, "TRUNCATE pbs_tou_assignment_history")


def test_the_assignments_can_be_reconstructed_as_they_were_known_at_an_earlier_moment(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v1 = active_tou_version(client, h, "TOU-U12D")
    v2 = active_tou_version(client, h, "TOU-U12E")
    p = seed.pbs(seed.zone())
    url = f"{BASE}/pbs-tou-assignments"
    far = TODAY + timedelta(days=400)
    client.post(
        url,
        headers=h,
        json={"pbs_id": p, "tou_schedule_version_id": v1, "effective_from": TODAY.isoformat()},
    )
    between = (
        conn.execute(text("SELECT clock_timestamp()")).scalar_one().isoformat()
    )  # after the first, before the change
    client.post(
        f"{url}/change",
        headers=h,
        json={
            "pbs_id": p,
            "tou_schedule_version_id": v2,
            "effective_from": far.isoformat(),
            "reason": "new tariff order",
        },
    )
    then = client.get(url + "/as-known", params={"at": between, "pbs_id": p}, headers=h).json()
    assert [(k["tou_schedule_version_id"], k["effective_to"]) for k in then] == [
        (v1, None)
    ]  # as it was before the change
    now = client.get(
        url + "/as-known",
        params={"at": datetime.now(ZoneInfo("UTC")).isoformat(), "pbs_id": p},
        headers=h,
    ).json()
    assert [k["tou_schedule_version_id"] for k in now] == [v1, v2] and now[0][
        "effective_to"
    ] is not None
    on = client.get(
        url + "/as-known", params={"at": between, "pbs_id": p, "on": TODAY.isoformat()}, headers=h
    ).json()
    assert [k["tou_schedule_version_id"] for k in on] == [v1]
    assert (
        client.get(
            url + "/as-known", params={"at": "2099-01-01T00:00:00", "pbs_id": p}, headers=h
        ).status_code
        == 422
    )  # no timezone


def test_only_schedule_readers_see_the_assignment_history_and_only_super_admins_cancel(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa = seed.pbs(seed.zone("ZA"), "PA")
    make_user(conn, seed, "ad@example.test", "PBS_ADMIN", pa)
    h = {"Authorization": f"Bearer {login(client, 'ad@example.test', PW).json()['access_token']}"}
    assert client.get(f"{BASE}/pbs-tou-assignments/history", headers=h).status_code == 403
    assert (
        client.get(
            f"{BASE}/pbs-tou-assignments/as-known?at=2099-01-01T00:00:00Z", headers=h
        ).status_code
        == 403
    )
    assert (
        client.delete(f"{BASE}/pbs-tou-assignments/1?reason=because of this", headers=h).status_code
        == 403
    )
    assert client.get(f"{BASE}/pbs-tou-assignments/history").status_code == 401


# ---- B8 (U-7): PBS without a schedule are visible, and nothing assigns one automatically ----------------------------------------------
def coverage(client: TestClient, h: dict[str, str], kind: str, **q: object) -> dict:  # type: ignore[type-arg]
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    r = client.get(f"{BASE}/schedule-coverage?kind={kind}&limit=200&{qs}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_new_pbs_has_no_schedule_and_is_listed_as_never_assigned_for_both_kinds(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    p = seed.pbs(seed.zone(), "NEWPBS")
    for kind in ("OPERATIONAL", "TOU"):
        c = coverage(client, h, kind)
        mine = [i for i in c["items"] if i["pbs_id"] == p]
        assert mine and mine[0]["status"] == "NEVER_ASSIGNED" and mine[0]["next_start"] is None, (
            kind
        )
        assert (
            c["pbs_total"] == c["covered_total"] + c["unscheduled_total"]
            and c["as_of"] == TODAY.isoformat()
        )


def test_an_explicit_tou_assignment_removes_the_pbs_from_the_list_from_its_start_date(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v = active_tou_version(client, h, "TOU-U7A")
    p = seed.pbs(seed.zone(), "SCHED1")
    client.post(
        f"{BASE}/pbs-tou-assignments",
        headers=h,
        json={"pbs_id": p, "tou_schedule_version_id": v, "effective_from": TOMORROW.isoformat()},
    )
    today = [i for i in coverage(client, h, "TOU")["items"] if i["pbs_id"] == p]
    assert (
        today
        and today[0]["status"] == "STARTS_LATER"
        and today[0]["next_start"] == TOMORROW.isoformat()
    )
    assert [
        i
        for i in coverage(client, h, "TOU", as_of=TOMORROW.isoformat())["items"]
        if i["pbs_id"] == p
    ] == []
    op = [i for i in coverage(client, h, "OPERATIONAL")["items"] if i["pbs_id"] == p]
    assert op and op[0]["status"] == "NEVER_ASSIGNED"  # the two kinds are independent


def test_an_ended_assignment_leaves_the_pbs_unscheduled_and_a_gap_is_reported(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    v = active_tou_version(client, h, "TOU-U7B")
    p = seed.pbs(seed.zone(), "ENDED1")
    conn.execute(
        text(
            "INSERT INTO pbs_tou_schedule_assignments (pbs_id, tou_schedule_version_id, effective_from, effective_to) "
            "VALUES (:p, :v, '2025-01-01', '2025-12-31')"
        ),
        {"p": p, "v": v},
    )
    ended = [i for i in coverage(client, h, "TOU")["items"] if i["pbs_id"] == p][0]
    assert (ended["status"], ended["last_end"]) == ("ENDED", "2025-12-31")
    conn.execute(
        text(
            "INSERT INTO pbs_tou_schedule_assignments (pbs_id, tou_schedule_version_id, effective_from) VALUES (:p, :v, '2099-01-01')"
        ),
        {"p": p, "v": v},
    )
    gap = [i for i in coverage(client, h, "TOU")["items"] if i["pbs_id"] == p][0]
    assert (gap["status"], gap["next_start"], gap["last_end"]) == (
        "GAP",
        "2099-01-01",
        "2025-12-31",
    )


def test_paging_cuts_the_list_but_never_the_counts_and_the_view_is_read_only(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = sup(client, conn, seed)
    for i in range(3):
        seed.pbs(seed.zone(f"Z{i}"), f"PG{i}")
    full = coverage(client, h, "TOU")
    one = client.get(f"{BASE}/schedule-coverage?kind=TOU&limit=1&offset=1", headers=h).json()
    assert (
        len(one["items"]) == 1
        and one["unscheduled_total"] == full["unscheduled_total"] >= 3
        and one["items"][0] == full["items"][1]
    )
    before = conn.execute(
        text(
            "SELECT (SELECT count(*) FROM pbs_tou_schedule_assignments), (SELECT count(*) FROM pbs_operational_schedule_assignments), "
            "(SELECT count(*) FROM audit_logs)"
        )
    ).one()
    coverage(client, h, "OPERATIONAL")
    after = conn.execute(
        text(
            "SELECT (SELECT count(*) FROM pbs_tou_schedule_assignments), (SELECT count(*) FROM pbs_operational_schedule_assignments), "
            "(SELECT count(*) FROM audit_logs)"
        )
    ).one()
    assert tuple(before) == tuple(after)  # looking never assigns or audits anything
    assert client.get(f"{BASE}/schedule-coverage?kind=OTHER", headers=h).status_code == 422


def test_only_schedule_readers_see_the_unscheduled_list(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa = seed.pbs(seed.zone("ZA"), "PA")
    make_user(conn, seed, "ad@example.test", "PBS_ADMIN", pa)
    h = {"Authorization": f"Bearer {login(client, 'ad@example.test', PW).json()['access_token']}"}
    assert client.get(f"{BASE}/schedule-coverage", headers=h).status_code == 403
    assert client.get(f"{BASE}/schedule-coverage").status_code == 401
