"""Feeder-based aggregation across levels (GF-10..GF-15, plan revision 2) on a real PostgreSQL, through HTTP.

Required by the owner's approval: historical reassignment, unassigned feeders, cross-level reconciliation, authorization
isolation; plus the feeder drift check (migration 0041). Forecast rows are SYNTHETIC test rows."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.config import get_settings
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for
from tests.integration.ml_helpers import approved_target, model_version, settings_with_tmp_artifacts
from tests.integration.test_drift_check import CHECK, DAYS, DHAKA, GOOD_EVAL, actual, rows, run

API = "/api/v1/forecasting"
BEFORE, AFTER = (
    "2026-01-09",
    "2026-01-10",
)  # feeder B moves from PBS N2 (Zone ZN) to PBS S1 (Zone ZS) on 2026-01-10
FC = (
    "INSERT INTO power_forecasts (feeder_id, target_definition_id, model_version_id, generated_at, forecast_origin, "
    "target_ts, horizon_hours, predicted_mw, input_cutoff, data_quality_status) VALUES (:f, :t, :m, "
    "CAST(:g AS timestamptz), CAST(:ts AS timestamptz) - interval '1 hour', CAST(:ts AS timestamptz), 1, :v, now(), 'OK')"
)
VALUES = {"A": "1", "B": "10", "C": "100", "D": "1000", "E": "5000"}


class World:
    """Zone ZN: PBS N1, N2. Zone ZS: PBS S1. Grid G1: A (N1), B (N2 until 01-09, then S1), C (S1). Grid G2: D (N1), E (never
    assigned). One ACTIVE feeder model per feeder; every feeder has a forecast at 09:00 on both days."""

    def __init__(self, client: TestClient, conn: Connection, seed: Seed) -> None:
        self.conn = conn
        settings = settings_with_tmp_artifacts()
        client.app.dependency_overrides[get_settings] = lambda: settings  # type: ignore[attr-defined]
        self.zn, self.zs = seed.zone("ZN"), seed.zone("ZS")
        self.p = {
            "N1": seed.pbs(self.zn, "N1"),
            "N2": seed.pbs(self.zn, "N2"),
            "S1": seed.pbs(self.zs, "S1"),
        }
        self.g1, self.g2 = seed.grid("G1"), seed.grid("G2")
        self.f = {c: seed.feeder(self.g1, c) for c in ("A", "B", "C")}
        self.f.update({c: seed.feeder(self.g2, c) for c in ("D", "E")})
        seed.assignment(self.f["A"], self.p["N1"], "2025-01-01")
        seed.assignment(
            self.f["B"], self.p["N2"], "2025-01-01", "2026-01-09"
        )  # inclusive end; adjacent periods
        seed.assignment(self.f["B"], self.p["S1"], "2026-01-10")
        seed.assignment(self.f["C"], self.p["S1"], "2025-01-01")
        seed.assignment(self.f["D"], self.p["N1"], "2025-01-01")
        u = seed.user()
        self.t = approved_target(seed, u)
        self.m = {
            c: model_version(
                seed, settings, self.t, None, u, feeder_id=fid, status="ACTIVE", real_artifact=False
            )
            for c, fid in self.f.items()
        }
        for day in (BEFORE, AFTER):
            for c, v in VALUES.items():
                self.fc(c, f"{day}T09:00:00+06:00", v)

    def fc(self, code: str, ts: str, mw: str) -> None:
        self.conn.execute(
            text(FC),
            dict(
                f=self.f[code], t=self.t, m=self.m[code], g="2026-01-08T00:00:00+06:00", ts=ts, v=mw
            ),
        )


def get(client: TestClient, h: dict[str, str], path: str, day: str, **q: Any) -> Any:
    return client.get(f"{API}/{path}", headers=h, params={"forecast_date": day, **q})


def nine(body: dict[str, Any]) -> dict[str, Any]:
    return next(x for x in body["hours"] if x["local_hour"] == 9)


def mw(x: str | None) -> Decimal:
    return Decimal(x) if x is not None else Decimal(0)


def test_historical_reassignment_unassigned_feeders_and_cross_level_reconciliation(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    expected = {  # (day) -> PBS totals at 09:00; E is unassigned and counts nowhere (GF-9a)
        BEFORE: {"N1": "1001", "N2": "10", "S1": "100"},
        AFTER: {"N1": "1001", "N2": None, "S1": "110"},
    }
    for day, per_pbs in expected.items():
        q = {"target_definition_id": w.t}
        zn = nine(get(client, su, f"zones/{w.zn}", day, **q).json())
        zs = nine(get(client, su, f"zones/{w.zs}", day, **q).json())
        breb = nine(get(client, su, "breb", day, **q).json())
        g1 = nine(get(client, su, f"grids/{w.g1}", day, **q).json())
        g2 = nine(get(client, su, f"grids/{w.g2}", day, **q).json())
        pbs_view = {b["code"]: b for z in (zn, zs) for b in z["breakdown"]}
        assert {c: pbs_view[c]["forecast_mw"] for c in per_pbs} == {
            c: (f"{Decimal(v):.3f}" if v is not None else None) for c, v in per_pbs.items()
        }, day
        # GF-10: on the day after the move B is S1's; before it, N2's. N2 then has nothing expected: MISSING, never zero
        b_source = next(s for z in (zn, zs) for s in z["sources"] if s["feeder_code"] == "B")
        assert b_source["pbs_code"] == ("N2" if day == BEFORE else "S1"), day
        if day == AFTER:
            assert (pbs_view["N2"]["status"], pbs_view["N2"]["total_feeder_count"]) == (
                "MISSING",
                0,
            )
        # reconciliation: PBS -> Zone -> BREB, and Grid -> BREB, each feeder-hour exactly once
        assert mw(zn["forecast_mw"]) == sum(mw(pbs_view[c]["forecast_mw"]) for c in ("N1", "N2"))
        assert mw(zs["forecast_mw"]) == mw(pbs_view["S1"]["forecast_mw"])
        assert (
            mw(breb["forecast_mw"])
            == mw(zn["forecast_mw"]) + mw(zs["forecast_mw"])
            == Decimal("1111")
        )
        assert mw(breb["forecast_mw"]) == mw(g1["forecast_mw"]) + mw(g2["forecast_mw"])
        assert sorted(s["feeder_code"] for s in breb["sources"]) == ["A", "B", "C", "D"]
        assert sorted(s["feeder_code"] for g in (g1, g2) for s in g["sources"]) == [
            "A",
            "B",
            "C",
            "D",
        ]
        assert sorted(s["feeder_code"] for z in (zn, zs) for s in z["sources"]) == [
            "A",
            "B",
            "C",
            "D",
        ]
        assert {(b["code"], b["forecast_mw"]) for b in breb["breakdown"]} == {
            ("ZN", zn["forecast_mw"]),
            ("ZS", zs["forecast_mw"]),
        }
        # GF-9a: E's forecast is listed for traceability on its Grid and on BREB, never summed anywhere
        assert [x["feeder_code"] for x in g2["excluded_unassigned"]] == ["E"]
        assert [x["feeder_code"] for x in breb["excluded_unassigned"]] == ["E"]
        assert all(x["status"] == "COMPLETE" for x in (zn, zs, breb, g1, g2)), day
        # traceability: every source names the stored row, model and origin
        stored = {
            r.id: (r.feeder_id, r.model_version_id, r.predicted_mw)
            for r in conn.execute(
                text("SELECT id, feeder_id, model_version_id, predicted_mw FROM power_forecasts")
            )
        }
        for s in breb["sources"]:
            assert stored[s["forecast_id"]] == (
                s["feeder_id"],
                s["model_version_id"],
                Decimal(s["predicted_mw"]),
            )
    totals = conn.execute(text("SELECT count(*), sum(predicted_mw) FROM power_forecasts")).one()
    assert tuple(totals) == (
        10,
        Decimal("12222.000"),
    )  # read-only: nothing written, rescaled or invented


def test_authorization_isolation_across_levels(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    q = {"target_definition_id": w.t}
    for role in (
        "SUPER_ADMIN",
        "REB_ADMIN",
        "REB_OPERATOR",
    ):  # GF-12: forecast:zone_read AND an ALL scope
        h = headers_for(client, conn, seed, role, f"{role.lower()}@example.test")
        assert get(client, h, "breb", AFTER, **q).status_code == 200, role
    viewer = headers_for(client, conn, seed, "REB_REPORT_VIEWER", "rv@example.test")
    conn.execute(  # even with grants covering every PBS, a GRANTED scope never reads BREB
        text(
            "INSERT INTO report_viewer_pbs_grants (user_id, pbs_id, reason) SELECT u.id, p.id, 'regional audit' "
            "FROM users u, pbs p WHERE u.email = 'rv@example.test' AND p.id IN (:a, :b, :c)"
        ),
        {"a": w.p["N1"], "b": w.p["N2"], "c": w.p["S1"]},
    )
    assert get(client, viewer, "breb", AFTER, **q).status_code == 404
    assert (
        get(client, viewer, f"zones/{w.zs}", AFTER, **q).status_code == 200
    )  # ZF-3: fully granted Zone
    for role in ("PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"):
        h = headers_for(client, conn, seed, role, f"{role.lower()}@example.test", w.p["S1"])
        assert get(client, h, "breb", AFTER, **q).status_code == 403, role
    assert get(client, {}, "breb", AFTER, **q).status_code == 401

    # GF-13: a PBS user sees the individual feeder values of its own PBS, only for hours those feeders are assigned to it
    s1 = headers_for(client, conn, seed, "PBS_OPERATOR", "s1@example.test", w.p["S1"])
    n2 = headers_for(client, conn, seed, "PBS_OPERATOR", "n2@example.test", w.p["N2"])
    body = client.get(f"{API}/pbs/{w.p['S1']}", headers=s1).json()
    assert body["availability"] == "OK"
    assert [(p["status"], p["predicted_mw"]) for p in body["points"]] == [("COMPLETE", "110.000")]
    assert sorted((s["feeder_code"], s["pbs_code"]) for s in body["points"][0]["sources"]) == [
        ("B", "S1"),
        ("C", "S1"),
    ]
    # N2 lost B on 01-10: the latest forecast (01-10) is not N2's, and N2 never sees B's post-move values
    n2_body = client.get(f"{API}/pbs/{w.p['N2']}", headers=n2).json()
    assert n2_body["availability"] == "NO_ACTIVE_MODEL" and n2_body["points"] == []
    assert client.get(f"{API}/pbs/{w.p['S1']}", headers=n2).status_code == 404
    # feeder model training details stay with all-PBS accounts (GF-13)
    assert client.get(f"{API}/models/{w.m['B']}", headers=s1).status_code == 404
    assert client.get(f"{API}/models?status=ACTIVE", headers=s1).json()["total"] == 0


def test_targets_that_do_not_sum_feeders_are_refused(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = World(client, conn, seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    mean = seed.one(  # a MEAN target (a draft: approved targets are immutable) can never be added up across feeders
        "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, feeder_aggregation, "
        "eligible_statuses, created_by) VALUES ('mean', 1, 'a long enough description', 'OPERATOR_ENTERED', "
        "CAST(:spec AS jsonb), 'MEAN', CAST(:e AS text[]), "
        "(SELECT id FROM users WHERE email = 'su@example.test')) RETURNING id",
        spec='{"type": "COLUMN", "column": "received_from_grid_mw"}',
        e=["APPROVED"],
    )
    for path in (f"zones/{w.zn}", "breb", f"grids/{w.g1}"):
        r = get(client, su, path, AFTER, target_definition_id=mean)
        assert r.status_code == 409 and "SUM" in r.json()["error"]["message"], path
    assert get(client, su, "breb", AFTER, target_definition_id=w.t).status_code == 200


def test_a_feeder_model_is_drift_checked_on_its_own_feeder(seed: Seed, conn: Connection) -> None:
    """0041 + GF-11: the scheduled drift check scores a feeder model against that feeder's actuals and records the feeder."""
    u = seed.user("fdrift@example.test")
    t = approved_target(seed, u)
    p = seed.pbs(seed.zone("ZFD"), "PFD")
    f = seed.feeder(seed.grid("GFD"), "FFD")
    a = seed.assignment(f, p, "2020-01-01")
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, "
            "received_from_grid_mw, status) VALUES (:a, :f, :p, :d, :h, :u, :v, 'APPROVED')"
        ),
        [dict(a=a, f=f, p=p, d=d, h=h, u=u, v=actual(h)) for d in DAYS for h in range(24)],
    )
    m = model_version(
        seed,
        settings_with_tmp_artifacts(),
        t,
        None,
        u,
        feeder_id=f,
        status="ACTIVE",
        real_artifact=False,
        evaluation=GOOD_EVAL,
    )
    now = datetime.now(UTC)
    fc_rows = []
    for d in DAYS:
        for h in range(24):
            ts = datetime(d.year, d.month, d.day, h, tzinfo=DHAKA)
            fc_rows.append(
                dict(
                    f=f,
                    t=t,
                    m=m,
                    o=ts - timedelta(hours=1),
                    ts=ts,
                    v=round(actual(h) * 2.0, 3),
                    g=now,
                )
            )
    conn.execute(
        text(
            "INSERT INTO power_forecasts (feeder_id, target_definition_id, model_version_id, generated_at, forecast_origin, "
            "target_ts, horizon_hours, predicted_mw, input_cutoff, data_quality_status) "
            "VALUES (:f, :t, :m, :g, :o, :ts, 1, :v, :g, 'OK')"
        ),
        fc_rows,
    )
    out = run(conn)
    assert out["failed"] == 0 and out["check_date"] == CHECK.isoformat()
    got = rows(conn)[m]
    assert got["result_status"] == "DRIFT_DETECTED" and got["n_matched"] > 0
    subject = conn.execute(
        text("SELECT pbs_id, feeder_id FROM model_drift_checks WHERE model_version_id = :m"),
        {"m": m},
    ).one()
    assert tuple(subject) == (None, f)
