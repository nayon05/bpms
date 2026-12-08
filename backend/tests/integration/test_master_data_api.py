"""Master data, scoping and reassignment through the HTTP API against a real PostgreSQL."""
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
SQUARE = {"type": "Polygon", "coordinates": [[[90, 23], [91, 23], [91, 24], [90, 24], [90, 23]]]}
BOWTIE = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}


def admin(client: TestClient, conn: Connection, seed: Seed) -> dict[str, str]:
    return headers_for(client, conn, seed, "SUPER_ADMIN", "root@example.test")


# ---- authentication / permissions --------------------------------------------------------------
def test_requires_authentication(client: TestClient) -> None:
    for path in ("zones", "pbs", "grids", "feeders", "network-assignments"):
        assert client.get(f"{API}/{path}").status_code == 401


def test_operator_can_read_but_not_write(client: TestClient, conn: Connection, seed: Seed) -> None:
    pbs = seed.pbs(seed.zone())
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pbs)
    assert client.get(f"{API}/zones", headers=h).status_code == 200
    assert client.post(f"{API}/zones", json={"code": "ZX", "name": "ZX"}, headers=h).status_code == 403
    assert client.delete(f"{API}/pbs/{pbs}", headers=h).status_code == 403


def test_account_without_scope_is_denied(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = headers_for(client, conn, seed, "REPORT_VIEWER", "v@example.test", None)
    assert client.get(f"{API}/pbs", headers=h).status_code == 403


# ---- CRUD, geography, audit --------------------------------------------------------------------
def test_crud_geography_and_audit(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    z = client.post(f"{API}/zones", json={"code": "Z1", "name": "North"}, headers=h)
    assert z.status_code == 201
    zid = z.json()["id"]
    assert client.patch(f"{API}/zones/{zid}", json={"name": "North Zone"}, headers=h).json()["name"] == "North Zone"
    assert client.patch(f"{API}/zones/{zid}", json={"name": None}, headers=h).status_code == 422

    pbs = client.post(f"{API}/pbs", headers=h, json={
        "zone_id": zid, "code": "P1", "name": "PBS One", "latitude": 23.8, "longitude": 90.4,
        "service_area": SQUARE})
    assert pbs.status_code == 201, pbs.text
    body = pbs.json()
    assert (body["latitude"], body["longitude"]) == (23.8, 90.4)
    assert body["service_area"]["type"] == "MultiPolygon"
    cleared = client.patch(f"{API}/pbs/{body['id']}", json={"latitude": None, "longitude": None}, headers=h)
    assert cleared.json()["latitude"] is None

    grid = client.post(f"{API}/grids", headers=h, json={"code": "G1", "name": "Grid One", "elevation_m": "12.5"})
    assert grid.status_code == 201 and grid.json()["latitude"] is None  # geography stays null until verified
    feeder = client.post(f"{API}/feeders", headers=h, json={"grid_id": grid.json()["id"], "code": "F1", "name": "F1"})
    assert feeder.status_code == 201

    listing = client.get(f"{API}/pbs?limit=1", headers=h).json()
    assert listing["total"] == 1 and listing["limit"] == 1
    actions = {r[0] for r in conn.execute(text("SELECT action FROM audit_logs"))}
    assert {"zone.create", "zone.update", "pbs.create", "pbs.update", "grid.create", "feeder.create"} <= actions


def test_geography_validation(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    zid = seed.zone()
    base = {"zone_id": zid, "code": "P9", "name": "P9"}
    assert client.post(f"{API}/pbs", json={**base, "latitude": 23.8}, headers=h).status_code == 422
    assert client.post(f"{API}/pbs", json={**base, "latitude": 95, "longitude": 90}, headers=h).status_code == 422
    assert client.post(f"{API}/pbs", json={**base, "service_area": {"type": "Point", "coordinates": [0, 0]}},
                       headers=h).status_code == 422
    bad = client.post(f"{API}/pbs", json={**base, "service_area": BOWTIE}, headers=h)
    assert bad.status_code == 409 and "valid geometry" in bad.json()["error"]["message"]


def test_duplicate_codes_conflict(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    assert client.post(f"{API}/zones", json={"code": "ZZ", "name": "A"}, headers=h).status_code == 201
    dup = client.post(f"{API}/zones", json={"code": "ZZ", "name": "B"}, headers=h)
    assert dup.status_code == 409 and "code already exists" in dup.json()["error"]["message"]


def test_delete_protection(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    z = seed.zone()
    p = seed.pbs(z)
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2026-01-01")
    u = seed.user()
    seed.entry(a, f, p, u, date="2026-02-01")
    assert client.delete(f"{API}/zones/{z}", headers=h).status_code == 409          # has PBS
    assert client.delete(f"{API}/feeders/{f}", headers=h).status_code == 409        # has assignment history
    assert client.delete(f"{API}/network-assignments/{a}", headers=h).status_code == 409  # has measurements


# ---- scoping -------------------------------------------------------------------------------------
def test_pbs_scope_isolation(client: TestClient, conn: Connection, seed: Seed) -> None:
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    g_shared, g_b_only = seed.grid("GS"), seed.grid("GB")
    fa, fb, fc = seed.feeder(g_shared, "FA"), seed.feeder(g_shared, "FB"), seed.feeder(g_b_only, "FC")
    seed.assignment(fa, pa, "2026-01-01")
    seed.assignment(fb, pb, "2026-01-01")
    seed.assignment(fc, pb, "2026-01-01")
    h = headers_for(client, conn, seed, "PBS_ADMIN", "a@example.test", pa)

    assert [i["id"] for i in client.get(f"{API}/pbs", headers=h).json()["items"]] == [pa]
    assert client.get(f"{API}/pbs/{pb}", headers=h).status_code == 404            # existence not leaked
    assert [i["id"] for i in client.get(f"{API}/zones", headers=h).json()["items"]] == [za]
    assert client.get(f"{API}/zones/{zb}", headers=h).status_code == 404
    assert [i["id"] for i in client.get(f"{API}/feeders", headers=h).json()["items"]] == [fa]
    assert client.get(f"{API}/feeders/{fb}", headers=h).status_code == 404
    assert [i["id"] for i in client.get(f"{API}/grids", headers=h).json()["items"]] == [g_shared]
    assert client.get(f"{API}/grids/{g_b_only}", headers=h).status_code == 404
    items = client.get(f"{API}/network-assignments", headers=h).json()["items"]
    assert {i["pbs_id"] for i in items} == {pa}
    assert client.get(f"{API}/network-assignments?pbs_id={pb}", headers=h).status_code == 404  # filter cannot widen scope


# ---- assignments ---------------------------------------------------------------------------------
def test_assignment_overlap_adjacency_and_as_of(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    z = seed.zone()
    p1, p2 = seed.pbs(z, "P1"), seed.pbs(z, "P2")
    f = seed.feeder(seed.grid())
    mk = lambda pbs, a, b=None: client.post(f"{API}/network-assignments", headers=h, json={  # noqa: E731
        "feeder_id": f, "pbs_id": pbs, "effective_from": a, "effective_to": b})
    assert mk(p1, "2026-01-01", "2026-03-31").status_code == 201
    assert mk(p2, "2026-03-31", "2026-06-30").status_code == 409     # shares 03-31 (inclusive)
    assert mk(p2, "2026-04-01").status_code == 201                   # adjacent is fine
    on = client.get(f"{API}/network-assignments?as_of=2026-03-31", headers=h).json()["items"]
    assert [i["pbs_id"] for i in on] == [p1]
    assert client.post(f"{API}/network-assignments", headers=h, json={
        "feeder_id": f, "pbs_id": p1, "effective_from": "2026-05-01", "effective_to": "2026-04-01"}).status_code == 422


def test_reassignment_preserves_history(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    f = seed.feeder(seed.grid())
    old = seed.assignment(f, pa, "2026-01-01")
    u = seed.user()
    old_entry = seed.entry(old, f, pa, u, date="2026-02-01")
    body = {"feeder_id": f, "pbs_id": pb, "effective_from": "2026-03-01", "reason": "network reconfiguration"}
    r = client.post(f"{API}/network-assignments/reassign", json=body, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["effective_from"] == "2026-03-01" and r.json()["effective_to"] is None
    closed = client.get(f"{API}/network-assignments/{old}", headers=h).json()
    assert closed["effective_to"] == "2026-02-28" and closed["pbs_id"] == pa
    zone_of_old = conn.execute(text("SELECT z.code FROM hourly_power_entries e JOIN pbs p ON p.id=e.pbs_id "
                                    "JOIN zones z ON z.id=p.zone_id WHERE e.id=:e"), {"e": old_entry}).scalar_one()
    assert zone_of_old == "ZA"                                        # history not rewritten
    assert conn.execute(text("SELECT count(*) FROM audit_logs WHERE action='assignment.reassign'")).scalar_one() == 1
    # same PBS again, and a backdated move that would orphan the existing measurement, are both rejected
    assert client.post(f"{API}/network-assignments/reassign", headers=h,
                       json={**body, "effective_from": "2026-04-01"}).status_code == 409
    assert client.post(f"{API}/network-assignments/reassign", headers=h,
                       json={**body, "effective_from": "2026-01-15"}).status_code == 409  # overlaps the later assignment


def test_backdated_reassignment_cannot_orphan_measurements(client: TestClient, conn: Connection, seed: Seed) -> None:
    """Planner passes (single open-ended assignment) so the DB guard trigger is what blocks this."""
    h = admin(client, conn, seed)
    z = seed.zone()
    pa, pb = seed.pbs(z, "PA"), seed.pbs(z, "PB")
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, pa, "2026-01-01")
    seed.entry(a, f, pa, seed.user(), date="2026-02-01")
    r = client.post(f"{API}/network-assignments/reassign", headers=h, json={
        "feeder_id": f, "pbs_id": pb, "effective_from": "2026-01-15", "reason": "backdated attempt"})
    assert r.status_code == 409 and "exclude existing measurements" in r.json()["error"]["message"]
    still = client.get(f"{API}/network-assignments/{a}", headers=h).json()
    assert still["effective_to"] is None  # nothing was changed


def test_zone_change_blocked_once_pbs_has_measurements(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    p = seed.pbs(za)
    assert client.patch(f"{API}/pbs/{p}", json={"zone_id": zb}, headers=h).status_code == 200  # no data yet
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2026-01-01")
    seed.entry(a, f, p, seed.user())
    r = client.patch(f"{API}/pbs/{p}", json={"zone_id": za}, headers=h)
    assert r.status_code == 409 and "Zone cannot change" in r.json()["error"]["message"]
