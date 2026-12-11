"""Zone forecast API (C6-R, ZF-1..ZF-4; GF revision 2) through HTTP on a real PostgreSQL: sums, completeness, basis, permission and
scope. Since GF-11 a PBS forecast is the sum of its feeders' forecasts, so every PBS here has one feeder that carries its forecasts
(one feeder per PBS keeps the PBS-level expectations of C6 unchanged)."""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.config import get_settings
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for
from tests.integration.ml_helpers import approved_target, model_version, settings_with_tmp_artifacts

API = "/api/v1/forecasting"
DAY = "2026-01-10"
FC = (
    "INSERT INTO power_forecasts (feeder_id, target_definition_id, model_version_id, generated_at, forecast_origin, "
    "target_ts, horizon_hours, predicted_mw, input_cutoff, data_quality_status) VALUES (:p, :t, :m, "
    "CAST(:g AS timestamptz), CAST(:ts AS timestamptz) - make_interval(hours => :h), CAST(:ts AS timestamptz), :h, "
    ":v, now(), 'OK')"
)


def hour(h: int, day: str = DAY) -> str:
    return f"{day}T{h:02d}:00:00+06:00"


class World:
    """Zone Z (PBS-1, PBS-2, PBS-3), Zone Y (PBS-Y), an empty Zone E; each PBS has one feeder F-<PBS> assigned since 2025 with
    one ACTIVE feeder model for target t."""

    def __init__(self, client: TestClient, conn: Connection, seed: Seed) -> None:
        self.conn, self.seed = conn, seed
        self.settings = settings_with_tmp_artifacts()
        client.app.dependency_overrides[get_settings] = lambda: self.settings  # type: ignore[attr-defined]
        self.z, self.y, self.e = seed.zone("Z"), seed.zone("Y"), seed.zone("E")
        self.p = {c: seed.pbs(self.z, c) for c in ("PBS-1", "PBS-2", "PBS-3")}
        self.p["PBS-Y"] = seed.pbs(self.y, "PBS-Y")
        self.g = seed.grid("GZ")
        self.f = {c: seed.feeder(self.g, f"F-{c}") for c in self.p}
        for c, pid in self.p.items():
            seed.assignment(self.f[c], pid, "2025-01-01")
        self.u = seed.user()
        self.t = approved_target(seed, self.u)
        self.m = {
            c: model_version(
                seed,
                self.settings,
                self.t,
                None,
                self.u,
                feeder_id=self.f[c],
                status="ACTIVE",
                real_artifact=False,
            )
            for c in self.p
        }

    def fc(
        self,
        code: str,
        ts: str,
        mw: str,
        h: int = 1,
        model: int | None = None,
        target: int | None = None,
        generated: str = "2026-01-09T00:00:00+06:00",
    ) -> None:
        self.conn.execute(
            text(FC),
            dict(
                p=self.f[code],
                t=target or self.t,
                m=model or self.m[code],
                g=generated,
                ts=ts,
                h=h,
                v=mw,
            ),
        )


def get(client: TestClient, h: dict[str, str], zone: int, **q: Any) -> Any:
    return client.get(f"{API}/zones/{zone}", headers=h, params={"forecast_date": DAY, **q})


def test_hourly_sum_partial_missing_and_the_owner_example(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    for code, mw in (("PBS-1", "100.125"), ("PBS-2", "150.250"), ("PBS-3", "9.000")):
        w.fc(code, hour(9), mw)  # 09:00: all three -> COMPLETE
    w.fc("PBS-1", hour(10), "100")  # 10:00: owner example, PBS-3 missing -> PARTIAL 250
    w.fc("PBS-2", hour(10), "150")
    w.fc("PBS-2", hour(11), "40")  # 11:00: two missing
    w.fc("PBS-Y", hour(9), "5000")  # another Zone: must never be summed into Z
    r = get(client, su, w.z, target_definition_id=w.t)
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["zone_code"], b["unit"], b["horizon_hours"], b["timezone"]) == (
        "Z",
        "MW",
        1,
        "Asia/Dhaka",
    )
    assert len(b["hours"]) == 24 and [x["local_hour"] for x in b["hours"]] == list(range(24))
    assert [p["code"] for p in b["pbs"]] == ["PBS-1", "PBS-2", "PBS-3"]  # PBS-Y is not a member
    h9, h10, h11, h12 = (b["hours"][i] for i in (9, 10, 11, 12))
    assert (
        h9["status"],
        h9["forecast_mw"],
        h9["available_feeder_count"],
        h9["total_feeder_count"],
    ) == (
        "COMPLETE",
        "259.375",
        3,
        3,
    )
    assert {s["pbs_code"]: s["predicted_mw"] for s in h9["sources"]} == {
        "PBS-1": "100.125",
        "PBS-2": "150.250",
        "PBS-3": "9.000",
    }
    assert (h10["status"], h10["forecast_mw"], h10["available_feeder_count"]) == (
        "PARTIAL",
        "250.000",
        2,
    )
    assert [(m["feeder_code"], m["pbs_code"]) for m in h10["missing_feeders"]] == [
        ("F-PBS-3", "PBS-3")
    ]
    assert [(x["code"], x["status"], x["forecast_mw"]) for x in h10["breakdown"]] == [
        ("PBS-1", "COMPLETE", "100.000"),
        ("PBS-2", "COMPLETE", "150.000"),
        ("PBS-3", "MISSING", None),
    ]
    assert (h11["status"], h11["forecast_mw"]) == ("PARTIAL", "40.000")
    assert [m["pbs_code"] for m in h11["missing_feeders"]] == ["PBS-1", "PBS-3"]
    assert (h12["status"], h12["forecast_mw"], h12["sources"]) == ("MISSING", None, [])
    assert b["summary"] == {"complete_hours": 1, "partial_hours": 2, "missing_hours": 21}
    assert b["daily"]["available"] is False and "U-6" in b["daily"]["reason"]
    assert b["generated_at"] is not None and any("NOT a Zone total" in n for n in b["notes"])
    y = get(client, su, w.y, target_definition_id=w.t).json()
    assert y["hours"][9]["forecast_mw"] == "5000.000" and y["hours"][9]["status"] == "COMPLETE"


def test_one_basis_no_duplicates_and_no_changes_to_forecasts(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    for code in ("PBS-1", "PBS-2", "PBS-3"):
        w.fc(code, hour(5), "10", h=1)
        w.fc(code, hour(5), "20", h=24)  # same hour, other lead time
    t2 = approved_target(seed, w.u, name="other")
    m2 = model_version(
        seed,
        w.settings,
        t2,
        None,
        w.u,
        feeder_id=w.f["PBS-1"],
        status="ACTIVE",
        real_artifact=False,
    )
    w.fc("PBS-1", hour(5), "777", target=t2, model=m2)  # other target: never mixed in
    newer = model_version(
        seed,
        w.settings,
        w.t,
        None,
        w.u,
        feeder_id=w.f["PBS-2"],
        status="CANDIDATE",
        real_artifact=False,
    )
    w.fc(
        "PBS-2", hour(5), "11", model=newer, generated="2026-01-09T12:00:00+06:00"
    )  # same key, newer
    before = conn.execute(text("SELECT count(*), sum(predicted_mw) FROM power_forecasts")).one()

    one = get(client, su, w.z, target_definition_id=w.t).json()["hours"][5]
    assert (one["status"], one["forecast_mw"], one["available_feeder_count"]) == (
        "COMPLETE",
        "31.000",
        3,
    )
    assert sorted(s["pbs_code"] for s in one["sources"]) == ["PBS-1", "PBS-2", "PBS-3"]  # each once
    assert {s["pbs_code"]: s["model_version_id"] for s in one["sources"]}["PBS-2"] == newer
    day_ahead = get(client, su, w.z, target_definition_id=w.t, horizon=24).json()["hours"][5]
    assert (day_ahead["forecast_mw"], day_ahead["status"]) == ("60.000", "COMPLETE")
    other = get(client, su, w.z, target_definition_id=t2).json()["hours"][5]
    assert (other["status"], other["forecast_mw"]) == ("PARTIAL", "777.000")
    assert get(client, su, w.z, target_definition_id=w.t, horizon=25).status_code == 422
    assert get(client, su, w.z, target_definition_id=w.t, horizon=0).status_code == 422
    after = conn.execute(text("SELECT count(*), sum(predicted_mw) FROM power_forecasts")).one()
    assert tuple(before) == tuple(after)  # read-only


def test_inactive_pbs_empty_zone_and_no_forecasts(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    # ZF-4 is a FEEDER property since GF-9a: an inactive feeder is expected only in an hour it has a forecast
    conn.execute(text("UPDATE feeders SET is_active = false WHERE id = :f"), {"f": w.f["PBS-3"]})
    w.fc("PBS-1", hour(1), "1")
    w.fc("PBS-2", hour(1), "2")
    w.fc("PBS-1", hour(2), "1")
    w.fc("PBS-2", hour(2), "2")
    w.fc(
        "PBS-3", hour(2), "4"
    )  # inactive feeder with a real forecast: summed and counted (ZF-4 / GF-9a)
    b = get(client, su, w.z, target_definition_id=w.t).json()
    assert (
        b["hours"][1]["status"],
        b["hours"][1]["forecast_mw"],
        b["hours"][1]["total_feeder_count"],
    ) == (
        "COMPLETE",
        "3.000",
        2,
    )
    assert (
        b["hours"][2]["forecast_mw"],
        b["hours"][2]["available_feeder_count"],
        b["hours"][2]["total_feeder_count"],
    ) == (
        "7.000",
        3,
        3,
    )
    nothing = get(client, su, w.z, target_definition_id=w.t, forecast_date="2026-02-01").json()
    assert all(x["status"] == "MISSING" and x["forecast_mw"] is None for x in nothing["hours"])
    assert nothing["summary"]["missing_hours"] == 24 and nothing["generated_at"] is None
    empty = get(client, su, w.e, target_definition_id=w.t).json()
    assert empty["pbs"] == [] and all(
        x["status"] == "MISSING" and x["total_feeder_count"] == 0 for x in empty["hours"]
    )
    assert get(client, su, 99_999_999, target_definition_id=w.t).status_code == 404
    assert get(client, su, w.z, target_definition_id=99_999_999).status_code == 404


def test_zone_read_permission_is_required(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = World(client, conn, seed)
    assert client.get(f"{API}/zones").status_code == 401
    assert get(client, {}, w.z, target_definition_id=w.t).status_code == 401
    for role, email, pbs in (
        ("PBS_ADMIN", "pa@example.test", w.p["PBS-1"]),
        ("PBS_OPERATOR", "po@example.test", w.p["PBS-1"]),
        ("PBS_REPORT_VIEWER", "pv@example.test", w.p["PBS-1"]),
    ):  # forecast:read but NOT forecast:zone_read
        h = headers_for(client, conn, seed, role, email, pbs)
        assert get(client, h, w.z, target_definition_id=w.t).status_code == 403, role
        assert client.get(f"{API}/zones", headers=h).status_code == 403, role
    for role, email in (
        ("SUPER_ADMIN", "su@example.test"),
        ("REB_ADMIN", "ra@example.test"),
        ("REB_OPERATOR", "ro@example.test"),
    ):
        h = headers_for(client, conn, seed, role, email)
        assert get(client, h, w.z, target_definition_id=w.t).status_code == 200, role
        assert {z["code"] for z in client.get(f"{API}/zones", headers=h).json()["items"]} >= {
            "Z",
            "Y",
            "E",
        }, role


def test_a_report_viewer_reads_only_fully_granted_zones(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    w.fc("PBS-Y", hour(3), "8")
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    v = headers_for(client, conn, seed, "REB_REPORT_VIEWER", "v@example.test")
    uid = conn.execute(text("SELECT id FROM users WHERE email = 'v@example.test'")).scalar_one()

    def grant(pbs: int) -> None:
        r = client.post(
            "/api/v1/report-viewer-access",
            headers=su,
            json={"user_id": uid, "pbs_id": pbs, "reason": "zone forecast audit"},
        )
        assert r.status_code == 201, r.text

    assert client.get(f"{API}/zones", headers=v).json()["items"] == []
    assert get(client, v, w.y, target_definition_id=w.t).status_code == 404
    grant(w.p["PBS-Y"])
    grant(w.p["PBS-1"])
    grant(w.p["PBS-2"])  # Z is only partly granted (PBS-3 is not)
    listed = client.get(f"{API}/zones", headers=v).json()
    assert [z["code"] for z in listed["items"]] == ["Y"] and listed["total"] == 1
    y = get(client, v, w.y, target_definition_id=w.t)
    assert y.status_code == 200 and y.json()["hours"][3]["forecast_mw"] == "8.000"
    assert get(client, v, w.z, target_definition_id=w.t).status_code == 404  # never a partial view
    assert (
        get(client, v, w.e, target_definition_id=w.t).status_code == 404
    )  # empty Zone: nothing granted
    grant(w.p["PBS-3"])
    assert get(client, v, w.z, target_definition_id=w.t).status_code == 200
