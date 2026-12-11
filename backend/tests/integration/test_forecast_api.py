"""Forecast read API, actuals, accuracy, models, training runs and promotion through HTTP (real PostgreSQL)."""

from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.config import Settings, get_settings
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for
from tests.integration.ml_helpers import approved_target, model_version, settings_with_tmp_artifacts

API = "/api/v1/forecasting"
# GF-11: forecasts are stored per FEEDER; a PBS forecast is the sum of the feeders assigned to it
FC = (
    "INSERT INTO power_forecasts (feeder_id, target_definition_id, model_version_id, generated_at, forecast_origin, "
    "target_ts, horizon_hours, predicted_mw, input_cutoff, data_quality_status) VALUES (:p, :t, :m, :g, "
    "CAST(:o AS timestamptz), CAST(:ts AS timestamptz), :h, :v, now(), :q)"
)
STRICT = {
    "min_relative_wape_improvement_pct": 99,
    "max_abs_bias_pct": 0,
    "min_folds": 1,
    "min_test_rows": 1,
    "required_horizons": [1],
}
LENIENT = {
    "min_relative_wape_improvement_pct": -1000,
    "max_abs_bias_pct": 1000,
    "min_folds": 1,
    "min_test_rows": 1,
    "required_horizons": [1, 24],
}


def use_settings(client: TestClient, settings: Settings) -> None:
    client.app.dependency_overrides[get_settings] = lambda: settings  # type: ignore[attr-defined]


def world(seed: Seed):  # type: ignore[no-untyped-def]
    pa, pb = seed.pbs(seed.zone("ZA"), "PA"), seed.pbs(seed.zone("ZB"), "PB")
    fa = seed.feeder(seed.grid("GA"), "FA")
    aa = seed.assignment(fa, pa, "2025-12-01")
    return pa, pb, fa, aa, seed.user()


def add_fc(conn, f, t, m, origin, h, ts, v, g="now()", q="OK"):  # type: ignore[no-untyped-def]
    """One stored FEEDER forecast (f = feeder id)."""
    conn.execute(text(FC.replace(":g", g)), dict(p=f, t=t, m=m, o=origin, ts=ts, h=h, v=v, q=q))


def feeder_model(seed: Seed, settings, t: int, feeder: int, u: int, **kw):  # type: ignore[no-untyped-def]
    return model_version(seed, settings, t, None, u, feeder_id=feeder, real_artifact=False, **kw)


def test_pbs_forecast_availability_scope_and_staleness(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, aa, u = world(seed)
    fa2 = seed.feeder(seed.grid("GA2"), "FA2")  # a second feeder of PA, on another Grid
    seed.assignment(fa2, pa, "2025-12-01")
    settings = settings_with_tmp_artifacts()
    use_settings(client, settings)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    op_a = headers_for(client, conn, seed, "PBS_OPERATOR", "a@example.test", pa)
    op_b = headers_for(client, conn, seed, "PBS_OPERATOR", "b@example.test", pb)

    r = client.get(f"{API}/pbs/{pa}", headers=op_a)
    assert (
        r.status_code == 200
        and r.json()["availability"] == "NO_ACTIVE_MODEL"
        and r.json()["points"] == []
    )
    t = approved_target(seed, u)
    pbs_model = model_version(seed, settings, t, pa, u, status="ACTIVE", real_artifact=False)
    assert (  # GF-11: a (retired) PBS-level model never makes a PBS forecast available
        client.get(f"{API}/pbs/{pa}", headers=op_a).json()["availability"] == "NO_ACTIVE_MODEL"
    )
    m = feeder_model(seed, settings, t, fa, u, status="ACTIVE")
    r = client.get(f"{API}/pbs/{pa}", headers=op_a).json()
    assert (
        r["availability"] == "NO_FORECAST_YET"
        and r["target"]["id"] == t
        and r["target"]["name"] == "t"
        and r["active_feeder_models"] == 1
    )

    o = "2026-01-10T10:00:00+06"
    for h, ts in (
        (1, "2026-01-10T11:00:00+06"),
        (6, "2026-01-10T16:00:00+06"),
        (24, "2026-01-11T10:00:00+06"),
    ):
        add_fc(conn, fa, t, m, o, h, ts, 100 + h)
    # an old PBS-level row (history) is never part of the PBS forecast
    conn.execute(
        text(
            "INSERT INTO power_forecasts (pbs_id, target_definition_id, model_version_id, forecast_origin, target_ts, "
            "horizon_hours, predicted_mw, input_cutoff, data_quality_status) VALUES (:p, :t, :m, CAST(:o AS timestamptz), "
            "CAST(:ts AS timestamptz), 1, 999, now(), 'OK')"
        ),
        dict(p=pa, t=t, m=pbs_model, o=o, ts="2026-01-10T11:00:00+06"),
    )
    body = client.get(f"{API}/pbs/{pa}", headers=op_a).json()
    assert body["availability"] == "OK" and [p["horizon_hours"] for p in body["points"]] == [
        1,
        6,
        24,
    ]
    # FA2 (active, assigned) has no forecast: every hour is PARTIAL = FA's value only, never a PBS total, FA2 named
    p1 = body["points"][0]
    assert p1["status"] == "PARTIAL" and float(p1["predicted_mw"]) == 101.0
    assert (p1["available_feeder_count"], p1["total_feeder_count"]) == (1, 2)
    assert [x["feeder_code"] for x in p1["missing_feeders"]] == ["FA2"]
    assert [(x["feeder_id"], x["model_version_id"]) for x in p1["sources"]] == [(fa, m)]
    assert (
        all(p["lower_mw"] is None and p["upper_mw"] is None for p in body["points"])
        and body["intervals_available"] is False
    )
    assert (
        body["data_quality_status"] == "OK"
        and body["stale"] is False
        and any("not an accuracy claim" in n for n in body["notes"])
    )
    add_fc(conn, fa2, t, m, o, 1, "2026-01-10T11:00:00+06", 50)
    p1 = client.get(f"{API}/pbs/{pa}?horizon=1", headers=op_a).json()["points"]
    assert [(p["status"], float(p["predicted_mw"])) for p in p1] == [("COMPLETE", 151.0)]
    assert [
        p["horizon_hours"]
        for p in client.get(f"{API}/pbs/{pa}?horizon=6", headers=op_a).json()["points"]
    ] == [6]
    assert client.get(f"{API}/pbs/{pa}?horizon=25", headers=op_a).status_code == 422
    conn.execute(text("UPDATE power_forecasts SET generated_at = now() - interval '2 days'"))
    assert client.get(f"{API}/pbs/{pa}", headers=op_a).json()["stale"] is True

    t2 = approved_target(
        seed, u, name="t2"
    )  # a second target with an ACTIVE feeder model for the same PBS
    m2 = feeder_model(seed, settings, t2, fa, u, status="ACTIVE")
    conn.execute(text("UPDATE ml_model_versions SET promoted_at = now() WHERE id=:m"), {"m": m2})
    latest = client.get(f"{API}/pbs/{pa}", headers=su).json()
    assert (
        latest["target"]["id"] == t2 and latest["other_active_targets"] == 1
    )  # most recently promoted
    assert latest["availability"] == "NO_FORECAST_YET"
    both = client.get(f"{API}/pbs/{pa}?target_definition_id={t}", headers=su).json()
    assert (
        both["target"]["id"] == t
        and both["other_active_targets"] == 0
        and both["availability"] == "OK"
    )

    assert (
        client.get(f"{API}/pbs/{pa}", headers=op_b).status_code == 404
    )  # cross-PBS: existence not leaked
    assert client.get(f"{API}/pbs/{pa}").status_code == 401
    assert client.get(f"{API}/pbs/999999", headers=su).status_code == 404


def load_day(
    conn: Connection,
    assignment: int,
    feeder: int,
    pbs: int,
    user: int,
    day: str,
    skip_hours=(),
    base=10,
):  # type: ignore[no-untyped-def]
    rows = [
        dict(a=assignment, f=feeder, p=pbs, d=day, h=h, u=user, v=base + h)
        for h in range(24)
        if h not in skip_hours
    ]
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, "
            "entered_by, received_from_grid_mw, status) VALUES (:a, :f, :p, :d, :h, :u, :v, 'APPROVED')"
        ),
        rows,
    )


def test_actuals_follow_the_target_definition_and_show_gaps(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, aa, u = world(seed)
    load_day(conn, aa, fa, pa, u, "2026-01-10", skip_hours=(5,))
    load_day(conn, aa, fa, pa, u, "2026-01-11")
    t = approved_target(seed, u)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "a@example.test", pa)
    r = client.get(
        f"{API}/pbs/{pa}/actuals",
        params={"target_definition_id": t, "date_from": "2026-01-10", "date_to": "2026-01-11"},
        headers=op,
    )
    assert r.status_code == 200, r.text
    j = r.json()
    assert (
        j["official"] is True
        and j["hour_convention"] == "HOUR_BEGINNING"
        and len(j["points"]) == 48
    )
    first = j["points"][0]
    assert (
        datetime.fromisoformat(first["ts"]).isoformat() == "2026-01-10T00:00:00+06:00"
        and first["value_mw"] == 10.0
    )
    gap = j["points"][5]
    assert (
        gap["status"] == "MISSING" and gap["value_mw"] is None and gap["feeders_reporting"] == 0
    )  # a gap is null, never filled
    assert j["points"][29]["value_mw"] == 10 + 5  # 2026-01-11 hour 5
    q = {"target_definition_id": t, "date_from": "2026-01-10", "date_to": "2026-01-11"}
    assert (
        client.get(
            f"{API}/pbs/{pa}/actuals", params={**q, "date_to": "2026-03-01"}, headers=op
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"{API}/pbs/{pa}/actuals", params={**q, "date_from": "2026-01-12"}, headers=op
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"{API}/pbs/{pa}/actuals", params={**q, "target_definition_id": 999999}, headers=op
        ).status_code
        == 404
    )
    draft = seed.one(
        "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, feeder_aggregation, "
        "eligible_statuses, created_by) VALUES ('d', 1, 'a long enough description', 'OPERATOR_ENTERED', "
        'CAST(\'{"type": "COLUMN", "column": "received_from_grid_mw"}\' AS jsonb), \'SUM\', CAST(:e AS text[]), :u) RETURNING id',
        e=["APPROVED"],
        u=u,
    )
    assert (
        client.get(
            f"{API}/pbs/{pa}/actuals", params={**q, "target_definition_id": draft}, headers=op
        ).status_code
        == 422
    )
    op_b = headers_for(client, conn, seed, "PBS_OPERATOR", "b@example.test", pb)
    assert client.get(f"{API}/pbs/{pa}/actuals", params=q, headers=op_b).status_code == 404


def test_accuracy_is_computed_from_stored_forecasts_and_known_actuals(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, aa, u = world(seed)
    late = seed.feeder(
        seed.grid("GL"), "FL"
    )  # joins PA on 01-11: its missing forecast makes that hour PARTIAL
    seed.assignment(late, pa, "2026-01-11")
    settings = settings_with_tmp_artifacts()
    use_settings(client, settings)
    load_day(conn, aa, fa, pa, u, "2026-01-10")  # actual at hour h = 10 + h; nothing on 01-11
    t = approved_target(seed, u)
    t2 = approved_target(seed, u, name="t2")
    m = feeder_model(seed, settings, t, fa, u)
    o0, o1 = "2026-01-10T00:00:00+06", "2026-01-10T01:00:00+06"
    add_fc(conn, fa, t, m, o0, 1, "2026-01-10T01:00:00+06", 12)  # actual 11 -> +1
    add_fc(conn, fa, t, m, o1, 1, "2026-01-10T02:00:00+06", 11)  # actual 12 -> -1
    add_fc(
        conn, fa, t, m, "2026-01-09T00:00:00+06", 24, "2026-01-10T00:00:00+06", 13
    )  # actual 10 -> +3 (COMPLETE: FL is not in PA yet on 01-10)
    add_fc(
        conn, fa, t, m, o1, 24, "2026-01-11T01:00:00+06", 30
    )  # FL missing: PARTIAL, never scored
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "a@example.test", pa)
    q = {"date_from": "2026-01-10", "date_to": "2026-01-11"}
    j = client.get(f"{API}/pbs/{pa}/accuracy", params=q, headers=op).json()
    g = {(x["model_version_id"], x["horizon_hours"]): x for x in j["groups"]}
    overall, h1, h24 = g[(None, None)], g[(None, 1)], g[(None, 24)]
    assert {x["algorithm"] for x in j["groups"]} == {"feeder_sum"}
    assert overall["n_forecasts"] == 3 and overall["n_matched"] == 3
    assert abs(overall["mae"] - 5 / 3) < 1e-3 and abs(overall["bias"] - 1.0) < 1e-3
    assert h1["mae"] == 1.0 and h1["bias"] == 0.0 and h1["small_sample"] is True
    assert h24["n_forecasts"] == 1 and h24["mae"] == 3.0
    assert (h24["incomplete_hours_excluded"], h1["incomplete_hours_excluded"]) == (1, 0)
    assert overall["incomplete_hours_excluded"] == 1
    assert (
        j["forecasts_pending"] == 0
        and j["drift"] == []
        and any("small_sample" in w for w in j["warnings"])
        and any("not an accuracy claim" in w for w in j["warnings"])
        and any("COMPLETE hours only" in w for w in j["warnings"])
    )
    only_other = client.get(
        f"{API}/pbs/{pa}/accuracy", params={**q, "target_definition_id": t2}, headers=op
    ).json()
    assert only_other["groups"] == []
    assert (
        client.get(
            f"{API}/pbs/{pa}/accuracy", params={**q, "date_to": "2026-06-01"}, headers=op
        ).status_code
        == 422
    )
    op_b = headers_for(client, conn, seed, "PBS_OPERATOR", "b@example.test", pb)
    assert client.get(f"{API}/pbs/{pa}/accuracy", params=q, headers=op_b).status_code == 404


def test_training_runs_models_promotion_and_status(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb, fa, aa, u = world(seed)
    settings = settings_with_tmp_artifacts()
    use_settings(client, settings)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    op_a = headers_for(client, conn, seed, "PBS_OPERATOR", "a@example.test", pa)
    admin_a = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    op_b = headers_for(client, conn, seed, "PBS_OPERATOR", "b@example.test", pb)
    t = approved_target(seed, u)

    req = {
        "target_definition_id": t,
        "feeder_id": fa,
        "eval_overrides": {"max_folds": 2, "horizons": [1, 6, 24]},
    }
    retired = client.post(
        f"{API}/training-runs", json={**req, "feeder_id": None, "pbs_id": pa}, headers=su
    )
    assert retired.status_code == 409 and "GF-11" in retired.json()["error"]["message"]
    assert (
        client.post(f"{API}/training-runs", json={**req, "pbs_id": pa}, headers=su).status_code
        == 422
    )  # exactly one subject
    r = client.post(f"{API}/training-runs", json=req, headers=su)
    assert r.status_code == 202 and r.json()["status"] == "QUEUED" and r.json()["job_id"]
    assert r.headers["location"] == f"/api/v1/forecasting/training-runs/{r.json()['id']}"
    run_id = r.json()["id"]
    assert (
        client.post(f"{API}/training-runs", json=req, headers=su).status_code == 409
    )  # one open run per target+feeder
    assert client.post(f"{API}/training-runs", json=req, headers=op_a).status_code == 403
    assert (
        client.post(
            f"{API}/training-runs", json={**req, "feeder_id": 999999}, headers=su
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/training-runs", json={**req, "eval_overrides": {"horizons": [0]}}, headers=su
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{API}/training-runs", json={**req, "model_name": "lstm"}, headers=su
        ).status_code
        == 422
    )
    # GF-13: feeder training details are for all-PBS accounts only, even for the feeder's own PBS
    assert client.get(f"{API}/training-runs/{run_id}", headers=su).status_code == 200
    assert client.get(f"{API}/training-runs/{run_id}", headers=op_a).status_code == 404
    assert client.get(f"{API}/training-runs/{run_id}", headers=op_b).status_code == 404
    assert [x["id"] for x in client.get(f"{API}/training-runs", headers=su).json()["items"]] == [
        run_id
    ]
    assert client.get(f"{API}/training-runs", headers=op_a).json()["total"] == 0
    assert client.get(f"{API}/training-runs", headers=op_b).json()["total"] == 0
    assert (
        client.get(f"{API}/training-runs?pbs_id={pa}", headers=op_b).status_code == 404
    )  # filter cannot widen scope

    m1 = model_version(seed, settings, t, None, u, feeder_id=fa)
    m2 = model_version(seed, settings, t, None, u, feeder_id=fa)
    listing = client.get(f"{API}/models?status=CANDIDATE", headers=su).json()
    assert listing["total"] == 2 and listing["items"][0]["evaluation_summary"]["n_folds_used"] == 3
    assert "evaluation" not in listing["items"][0]
    assert {x["feeder_id"] for x in listing["items"]} == {fa}
    detail = client.get(f"{API}/models/{m1}", headers=su).json()
    assert "evaluation" in detail and "feature_spec" in detail and detail["pbs_id"] is None
    assert client.get(f"{API}/models/{m1}", headers=op_a).status_code == 404  # GF-13
    assert client.get(f"{API}/models?status=CANDIDATE", headers=op_a).json()["total"] == 0
    old = model_version(
        seed, settings, t, pa, u
    )  # a PBS-level model: history, still readable in scope
    assert client.get(f"{API}/models/{old}", headers=op_a).status_code == 200
    assert client.get(f"{API}/models/{old}", headers=op_b).status_code == 404
    assert client.post(f"{API}/models/{old}/promote", json=LENIENT, headers=su).status_code == 409

    assert (
        client.post(
            f"{API}/models/{m1}/promote", json={"max_abs_bias_pct": 5}, headers=su
        ).status_code
        == 422
    )  # criteria are required
    assert (
        client.post(f"{API}/models/{m1}/promote", json=LENIENT, headers=admin_a).status_code == 403
    )
    assert client.post(f"{API}/models/{m1}/promote", json=LENIENT, headers=op_a).status_code == 403
    refused = client.post(f"{API}/models/{m1}/promote", json=STRICT, headers=su)
    assert (
        refused.status_code == 409
        and "Acceptance criteria not met" in refused.json()["error"]["message"]
    )
    ok = client.post(f"{API}/models/{m1}/promote", json=LENIENT, headers=su)
    assert (
        ok.status_code == 200
        and ok.json()["status"] == "ACTIVE"
        and ok.json()["acceptance"]["passed"] is True
    )
    assert (
        client.post(f"{API}/models/{m1}/rollback", headers=su).status_code == 409
    )  # nothing to roll back to
    assert (
        client.post(f"{API}/models/{m2}/promote", json=LENIENT, headers=su).json()["supersedes_id"]
        == m1
    )
    back = client.post(f"{API}/models/{m2}/rollback", headers=su)
    assert back.status_code == 200 and back.json()["id"] == m1 and back.json()["status"] == "ACTIVE"
    assert client.get(f"{API}/models/{m2}", headers=su).json()["archive_reason"] == "ROLLED_BACK"

    m3 = model_version(seed, settings, t, None, u, feeder_id=fa)
    assert (
        client.post(f"{API}/models/{m3}/reject", json={"reason": "no"}, headers=su).status_code
        == 422
    )
    assert (
        client.post(
            f"{API}/models/{m3}/reject", json={"reason": "worse than baseline"}, headers=su
        ).json()["status"]
        == "REJECTED"
    )
    assert client.post(f"{API}/models/{m3}/promote", json=LENIENT, headers=su).status_code == 409

    st = client.get(f"{API}/status", headers=su)
    assert st.status_code == 200 and {"alerts", "workers", "queue", "active_models"} <= set(
        st.json()
    )
    assert (
        client.get(f"{API}/status", headers=op_a).status_code == 403
    )  # infrastructure details are restricted
    assert client.get(f"{API}/models").status_code == 401
    actions = {
        r[0]
        for r in conn.execute(
            text(
                "SELECT action FROM audit_logs WHERE entity_type IN ('ml_model_version', 'ml_training_run')"
            )
        )
    }
    assert {"model.train_requested", "model.promote", "model.rollback", "model.reject"} <= actions


def test_overview_matches_the_three_endpoints_and_respects_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    from datetime import timedelta

    from app.shared.timezone import business_today

    pa, pb, fa, aa, u = world(seed)
    settings = settings_with_tmp_artifacts()
    use_settings(client, settings)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su3@example.test")
    op_a = headers_for(client, conn, seed, "PBS_OPERATOR", "a3@example.test", pa)
    op_b = headers_for(client, conn, seed, "PBS_OPERATOR", "b3@example.test", pb)
    ov = f"{API}/pbs/{pa}/overview"

    # no active model: forecast says so, there is nothing to apply for actuals, accuracy is not attempted
    body = client.get(ov, headers=op_a).json()
    assert body["forecast"]["availability"] == "NO_ACTIVE_MODEL" and body["actuals"] is None
    assert body["accuracy"] is None and body["errors"] == {}

    t = approved_target(seed, u)
    m = feeder_model(seed, settings, t, fa, u, status="ACTIVE")
    body = client.get(ov, headers=op_a).json()
    assert (
        body["forecast"]["availability"] == "NO_FORECAST_YET"
        and body["actuals"]["target_definition_id"] == t
    )
    assert body["accuracy"] is None

    for h, ts in ((1, "2026-01-10T11:00:00+06"), (24, "2026-01-11T10:00:00+06")):
        add_fc(conn, fa, t, m, "2026-01-10T10:00:00+06", h, ts, 100 + h)
    body = client.get(ov, headers=op_a).json()
    single = client.get(f"{API}/pbs/{pa}", headers=op_a).json()
    assert body["forecast"] == single  # same payload as the dedicated endpoint
    today = business_today(settings.business_timezone)
    plain_actuals = client.get(
        f"{API}/pbs/{pa}/actuals",
        headers=op_a,
        params={
            "target_definition_id": t,
            "date_from": str(today - timedelta(days=2)),
            "date_to": str(today),
        },
    ).json()
    assert body["actuals"]["points"] == plain_actuals["points"] and body["actuals"][
        "date_to"
    ] == str(today)
    plain_acc = client.get(
        f"{API}/pbs/{pa}/accuracy",
        headers=op_a,
        params={"date_from": str(today - timedelta(days=13)), "date_to": str(today)},
    ).json()
    assert body["accuracy"]["groups"] == plain_acc["groups"] and body["errors"] == {}

    # horizon filter and window parameters are honoured; bad values are rejected
    assert [
        p["horizon_hours"]
        for p in client.get(f"{ov}?horizon=24", headers=op_a).json()["forecast"]["points"]
    ] == [24]
    assert client.get(f"{ov}?actuals_days=1", headers=op_a).json()["actuals"]["date_from"] == str(
        today
    )
    for bad in ("horizon=25", "actuals_days=0", "actuals_days=32", "accuracy_days=91"):
        assert client.get(f"{ov}?{bad}", headers=op_a).status_code == 422

    # scope and authentication are enforced exactly like the other forecast endpoints
    assert client.get(ov, headers=op_b).status_code == 404
    assert client.get(ov).status_code == 401
    assert client.get(f"{API}/pbs/999999/overview", headers=su).status_code == 404
    assert client.get(ov, headers=su).status_code == 200
