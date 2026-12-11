"""Grid forecast API (GF-1..GF-15, plan revision 2) through HTTP on a real PostgreSQL: feeder sums, completeness, expected feeders, basis,
permission and scope. Forecast rows are SYNTHETIC test rows."""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.config import get_settings
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for
from tests.integration.ml_helpers import approved_target, settings_with_tmp_artifacts

API = "/api/v1/forecasting"
DAY = "2026-01-10"
FC = (
    "INSERT INTO power_forecasts (pbs_id, feeder_id, target_definition_id, model_version_id, generated_at, forecast_origin, "
    "target_ts, horizon_hours, predicted_mw, input_cutoff, data_quality_status) VALUES (:p, :f, :t, :m, "
    "CAST(:g AS timestamptz), CAST(:ts AS timestamptz) - make_interval(hours => :h), CAST(:ts AS timestamptz), :h, "
    ":v, now(), 'OK')"
)


def hour(h: int, day: str = DAY) -> str:
    return f"{day}T{h:02d}:00:00+06:00"


class World:
    """Grid G: F-1, F-2, F-3 (active, assigned to PBS P), F-OFF (inactive, assigned), F-NEW (active, assigned only from
    2026-02-01); Grid H: F-H. One feeder model per feeder for target t; PBS P also has a PBS model and PBS forecasts."""

    def __init__(self, client: TestClient, conn: Connection, seed: Seed) -> None:
        self.conn, self.seed = conn, seed
        self.settings = settings_with_tmp_artifacts()
        client.app.dependency_overrides[get_settings] = lambda: self.settings  # type: ignore[attr-defined]
        self.pbs = seed.pbs(seed.zone("Z"), "P")
        self.g, self.h = seed.grid("G"), seed.grid("H")
        self.f = {c: seed.feeder(self.g, c) for c in ("F-1", "F-2", "F-3", "F-OFF", "F-NEW")}
        self.f["F-H"] = seed.feeder(self.h, "F-H")
        for c in ("F-1", "F-2", "F-3", "F-OFF", "F-H"):
            seed.assignment(self.f[c], self.pbs, "2025-01-01")
        seed.assignment(self.f["F-NEW"], self.pbs, "2026-02-01")
        conn.execute(
            text("UPDATE feeders SET is_active = false WHERE id = :f"), {"f": self.f["F-OFF"]}
        )
        self.u = seed.user()
        self.t = approved_target(seed, self.u)
        self.m = {c: self.model(feeder=fid) for c, fid in self.f.items()}
        self.pbs_model = self.model(pbs=self.pbs)

    def model(
        self, *, feeder: int | None = None, pbs: int | None = None, target: int | None = None
    ) -> int:
        run = self.seed.one(
            "INSERT INTO ml_training_runs (target_definition_id, pbs_id, feeder_id, status, requested_by, date_from, "
            "date_to, model_name) VALUES (:t, :p, :f, 'SUCCEEDED', :u, '2025-01-01', '2025-12-31', 'hist_gbr') RETURNING id",
            t=target or self.t,
            p=pbs,
            f=feeder,
            u=self.u,
        )
        return self.seed.one(
            "INSERT INTO ml_model_versions (target_definition_id, pbs_id, feeder_id, training_run_id, algorithm, "
            "artifact_path, artifact_sha256, artifact_format, feature_spec, hyperparameters, dataset_hash, data_cutoff, "
            "evaluation) VALUES (:t, :p, :f, :r, 'hist_gbr', 'x/fake.joblib', :sha, 'joblib_sklearn', "
            "CAST('{\"horizons\": [1, 24]}' AS jsonb), CAST('{}' AS jsonb), :dh, now(), CAST('{}' AS jsonb)) RETURNING id",
            t=target or self.t,
            p=pbs,
            f=feeder,
            r=run,
            sha="a" * 64,
            dh="b" * 64,
        )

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
                p=None,
                f=self.f[code],
                t=target or self.t,
                m=model or self.m[code],
                g=generated,
                ts=ts,
                h=h,
                v=mw,
            ),
        )

    def pbs_fc(self, ts: str, mw: str) -> None:
        self.conn.execute(
            text(FC),
            dict(
                p=self.pbs,
                f=None,
                t=self.t,
                m=self.pbs_model,
                g="2026-01-09T00:00:00+06:00",
                ts=ts,
                h=1,
                v=mw,
            ),
        )


def get(client: TestClient, h: dict[str, str], grid: int, **q: Any) -> Any:
    return client.get(f"{API}/grids/{grid}", headers=h, params={"forecast_date": DAY, **q})


def by_hour(body: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {x["local_hour"]: x for x in body["hours"]}


def test_hourly_feeder_sum_partial_missing_and_gf9a(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    for code, mw in (("F-1", "40.125"), ("F-2", "60.250"), ("F-3", "9.000")):
        w.fc(code, hour(9), mw)  # 09:00: all three expected feeders -> COMPLETE
    w.fc("F-1", hour(10), "40")  # 10:00: one available -> PARTIAL
    w.fc("F-3", hour(10), "10")
    w.fc(
        "F-OFF", hour(11), "5"
    )  # 11:00: only the inactive feeder: counted with its forecast, others missing
    w.fc("F-H", hour(9), "999")  # another Grid's feeder: never summed into G
    w.pbs_fc(hour(9), "777")  # a PBS forecast: never used by a Grid (GF-1)
    w.fc(
        "F-NEW", hour(12), "500"
    )  # GF-9a: F-NEW has no PBS assignment yet: listed as excluded, never summed
    r = get(client, su, w.g, target_definition_id=w.t)
    assert r.status_code == 200, r.text
    body = r.json()
    hours = by_hour(body)
    assert len(body["hours"]) == 24 and body["unit"] == "MW" and body["horizon_hours"] == 1
    assert "daily" not in body  # GF-4: hourly only
    nine = hours[9]
    assert nine["status"] == "COMPLETE" and nine["forecast_mw"] == "109.375"
    assert (
        nine["available_feeder_count"],
        nine["total_feeder_count"],
        nine["missing_feeders"],
    ) == (3, 3, [])
    assert {s["feeder_code"] for s in nine["sources"]} == {"F-1", "F-2", "F-3"}
    ten = hours[10]
    assert ten["status"] == "PARTIAL" and ten["forecast_mw"] == "50.000"
    assert [(m["feeder_code"], m["pbs_code"]) for m in ten["missing_feeders"]] == [("F-2", "P")]
    assert all(s["pbs_code"] == "P" for s in nine["sources"])
    eleven = hours[11]
    assert eleven["status"] == "PARTIAL" and eleven["forecast_mw"] == "5.000"
    assert (eleven["available_feeder_count"], eleven["total_feeder_count"]) == (1, 4)
    assert hours[0]["status"] == "MISSING" and hours[0]["forecast_mw"] is None
    twelve = hours[12]
    assert (twelve["status"], twelve["forecast_mw"], twelve["total_feeder_count"]) == (
        "MISSING",
        None,
        3,
    )
    assert [(x["feeder_code"], x["reason"]) for x in twelve["excluded_unassigned"]] == [
        ("F-NEW", "NO_PBS_ASSIGNMENT")
    ]
    assert body["summary"] == {"complete_hours": 1, "partial_hours": 2, "missing_hours": 21}
    feeders = {f["code"]: f for f in body["feeders"]}
    assert set(feeders) == {"F-1", "F-2", "F-3", "F-NEW", "F-OFF"}  # every feeder of G, none of H
    assert feeders["F-OFF"]["is_active"] is False and feeders["F-NEW"]["is_active"] is True
    assert body["generated_at"] == "2026-01-09T00:00:00+06:00"  # newest generated_at used


def test_one_target_one_lead_time_and_the_latest_generated_forecast(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    newer = w.model(feeder=w.f["F-1"])
    w.fc("F-1", hour(9), "10", generated="2026-01-09T00:00:00+06:00")
    w.fc(
        "F-1", hour(9), "12", model=newer, generated="2026-01-09T01:00:00+06:00"
    )  # latest generated wins
    w.fc("F-2", hour(9), "20", h=24)  # another lead time: not used for horizon=1
    other = approved_target(seed, w.u, name="other")
    w.fc(
        "F-3", hour(9), "30", model=w.model(feeder=w.f["F-3"], target=other), target=other
    )  # another target
    nine = by_hour(get(client, su, w.g, target_definition_id=w.t).json())[9]
    assert nine["status"] == "PARTIAL" and nine["forecast_mw"] == "12.000"
    assert [s["model_version_id"] for s in nine["sources"]] == [newer]
    lead24 = by_hour(get(client, su, w.g, target_definition_id=w.t, horizon=24).json())[9]
    assert lead24["forecast_mw"] == "20.000" and [s["feeder_code"] for s in lead24["sources"]] == [
        "F-2"
    ]
    assert get(client, su, w.g, target_definition_id=w.t, horizon=25).status_code == 422
    assert get(client, su, w.g, target_definition_id=10**9).status_code == 404
    assert get(client, su, 10**9, target_definition_id=w.t).status_code == 404


def test_permission_and_all_scope_only(client: TestClient, conn: Connection, seed: Seed) -> None:
    w = World(client, conn, seed)
    for role in ("SUPER_ADMIN", "REB_ADMIN", "REB_OPERATOR"):
        h = headers_for(client, conn, seed, role, f"{role.lower()}@example.test")
        assert get(client, h, w.g, target_definition_id=w.t).status_code == 200, role
        listed = client.get(f"{API}/grids", headers=h).json()
        assert [g["code"] for g in listed["items"]] == ["G", "H"] and listed["total"] == 2
    viewer = headers_for(client, conn, seed, "REB_REPORT_VIEWER", "rv@example.test")
    conn.execute(  # even with a grant covering every feeder's PBS, a non-ALL scope gets no Grid (GF-8)
        text(
            "INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, reason) SELECT id, :p, 'regional audit' FROM users "
            "WHERE email = 'rv@example.test'"
        ),
        {"p": w.pbs},
    )
    assert get(client, viewer, w.g, target_definition_id=w.t).status_code == 404
    assert client.get(f"{API}/grids", headers=viewer).json() == {
        "items": [],
        "total": 0,
        "limit": 50,
        "offset": 0,
    }
    for role in ("PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"):  # no forecast:grid_read
        h = headers_for(client, conn, seed, role, f"{role.lower()}@example.test", w.pbs)
        assert get(client, h, w.g, target_definition_id=w.t).status_code == 403, role
        assert client.get(f"{API}/grids", headers=h).status_code == 403, role
    assert client.get(f"{API}/grids").status_code == 401
