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
    assert (
        client.post(f"{API}/zones", json={"code": "ZX", "name": "ZX"}, headers=h).status_code == 403
    )
    assert client.delete(f"{API}/pbs/{pbs}", headers=h).status_code == 403


def test_account_without_scope_is_denied(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "v@example.test", None)
    assert client.get(f"{API}/pbs", headers=h).status_code == 403


# ---- CRUD, geography, audit --------------------------------------------------------------------
def test_crud_geography_and_audit(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    z = client.post(f"{API}/zones", json={"code": "Z1", "name": "North"}, headers=h)
    assert z.status_code == 201
    zid = z.json()["id"]
    assert (
        client.patch(f"{API}/zones/{zid}", json={"name": "North Zone"}, headers=h).json()["name"]
        == "North Zone"
    )
    assert client.patch(f"{API}/zones/{zid}", json={"name": None}, headers=h).status_code == 422

    pbs = client.post(
        f"{API}/pbs",
        headers=h,
        json={
            "zone_id": zid,
            "code": "P1",
            "name": "PBS One",
            "latitude": 23.8,
            "longitude": 90.4,
            "service_area": SQUARE,
        },
    )
    assert pbs.status_code == 201, pbs.text
    body = pbs.json()
    assert (body["latitude"], body["longitude"]) == (23.8, 90.4)
    assert body["service_area"]["type"] == "MultiPolygon"
    cleared = client.patch(
        f"{API}/pbs/{body['id']}", json={"latitude": None, "longitude": None}, headers=h
    )
    assert cleared.json()["latitude"] is None

    grid = client.post(
        f"{API}/grids", headers=h, json={"code": "G1", "name": "Grid One", "elevation_m": "12.5"}
    )
    assert (
        grid.status_code == 201 and grid.json()["latitude"] is None
    )  # geography stays null until verified
    feeder = client.post(
        f"{API}/feeders", headers=h, json={"grid_id": grid.json()["id"], "code": "F1", "name": "F1"}
    )
    assert feeder.status_code == 201

    listing = client.get(f"{API}/pbs?limit=1", headers=h).json()
    assert listing["total"] == 1 and listing["limit"] == 1
    actions = {r[0] for r in conn.execute(text("SELECT action FROM audit_logs"))}
    assert {
        "zone.create",
        "zone.update",
        "pbs.create",
        "pbs.update",
        "grid.create",
        "feeder.create",
    } <= actions


def test_geography_validation(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    zid = seed.zone()
    base = {"zone_id": zid, "code": "P9", "name": "P9"}
    assert client.post(f"{API}/pbs", json={**base, "latitude": 23.8}, headers=h).status_code == 422
    assert (
        client.post(
            f"{API}/pbs", json={**base, "latitude": 95, "longitude": 90}, headers=h
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{API}/pbs",
            json={**base, "service_area": {"type": "Point", "coordinates": [0, 0]}},
            headers=h,
        ).status_code
        == 422
    )
    bad = client.post(f"{API}/pbs", json={**base, "service_area": BOWTIE}, headers=h)
    assert bad.status_code == 409 and "valid geometry" in bad.json()["error"]["message"]


def test_duplicate_codes_conflict(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    assert (
        client.post(f"{API}/zones", json={"code": "ZZ", "name": "A"}, headers=h).status_code == 201
    )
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
    assert client.delete(f"{API}/zones/{z}", headers=h).status_code == 409  # has PBS
    assert (
        client.delete(f"{API}/feeders/{f}", headers=h).status_code == 409
    )  # has assignment history
    assert (
        client.delete(f"{API}/network-assignments/{a}", headers=h).status_code == 409
    )  # has measurements


# ---- scoping -------------------------------------------------------------------------------------
def test_pbs_scope_isolation(client: TestClient, conn: Connection, seed: Seed) -> None:
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    g_shared, g_b_only = seed.grid("GS"), seed.grid("GB")
    fa, fb, fc = (
        seed.feeder(g_shared, "FA"),
        seed.feeder(g_shared, "FB"),
        seed.feeder(g_b_only, "FC"),
    )
    seed.assignment(fa, pa, "2026-01-01")
    seed.assignment(fb, pb, "2026-01-01")
    seed.assignment(fc, pb, "2026-01-01")
    h = headers_for(client, conn, seed, "PBS_ADMIN", "a@example.test", pa)

    assert [i["id"] for i in client.get(f"{API}/pbs", headers=h).json()["items"]] == [pa]
    assert client.get(f"{API}/pbs/{pb}", headers=h).status_code == 404  # existence not leaked
    assert [i["id"] for i in client.get(f"{API}/zones", headers=h).json()["items"]] == [za]
    assert client.get(f"{API}/zones/{zb}", headers=h).status_code == 404
    assert [i["id"] for i in client.get(f"{API}/feeders", headers=h).json()["items"]] == [fa]
    assert client.get(f"{API}/feeders/{fb}", headers=h).status_code == 404
    assert [i["id"] for i in client.get(f"{API}/grids", headers=h).json()["items"]] == [g_shared]
    assert client.get(f"{API}/grids/{g_b_only}", headers=h).status_code == 404
    items = client.get(f"{API}/network-assignments", headers=h).json()["items"]
    assert {i["pbs_id"] for i in items} == {pa}
    assert (
        client.get(f"{API}/network-assignments?pbs_id={pb}", headers=h).status_code == 404
    )  # filter cannot widen scope


# ---- assignments ---------------------------------------------------------------------------------
def test_assignment_overlap_adjacency_and_as_of(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    z = seed.zone()
    p1, p2 = seed.pbs(z, "P1"), seed.pbs(z, "P2")
    f = seed.feeder(seed.grid())

    def mk(pbs, a, b=None):
        return client.post(
            f"{API}/network-assignments",
            headers=h,
            json={
                "feeder_id": f,
                "pbs_id": pbs,
                "effective_from": a,
                "effective_to": b,
            },
        )

    assert mk(p1, "2026-01-01", "2026-03-31").status_code == 201
    assert mk(p2, "2026-03-31", "2026-06-30").status_code == 409  # shares 03-31 (inclusive)
    assert mk(p2, "2026-04-01").status_code == 201  # adjacent is fine
    on = client.get(f"{API}/network-assignments?as_of=2026-03-31", headers=h).json()["items"]
    assert [i["pbs_id"] for i in on] == [p1]
    assert (
        client.post(
            f"{API}/network-assignments",
            headers=h,
            json={
                "feeder_id": f,
                "pbs_id": p1,
                "effective_from": "2026-05-01",
                "effective_to": "2026-04-01",
            },
        ).status_code
        == 422
    )


def test_reassignment_preserves_history(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = admin(client, conn, seed)
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    f = seed.feeder(seed.grid())
    old = seed.assignment(f, pa, "2026-01-01")
    u = seed.user()
    old_entry = seed.entry(old, f, pa, u, date="2026-02-01")
    body = {
        "feeder_id": f,
        "pbs_id": pb,
        "effective_from": "2026-03-01",
        "reason": "network reconfiguration",
    }
    r = client.post(f"{API}/network-assignments/reassign", json=body, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["effective_from"] == "2026-03-01" and r.json()["effective_to"] is None
    closed = client.get(f"{API}/network-assignments/{old}", headers=h).json()
    assert closed["effective_to"] == "2026-02-28" and closed["pbs_id"] == pa
    zone_of_old = conn.execute(
        text(
            "SELECT z.code FROM hourly_power_entries e JOIN pbs p ON p.id=e.pbs_id "
            "JOIN zones z ON z.id=p.zone_id WHERE e.id=:e"
        ),
        {"e": old_entry},
    ).scalar_one()
    assert zone_of_old == "ZA"  # history not rewritten
    assert (
        conn.execute(
            text("SELECT count(*) FROM audit_logs WHERE action='assignment.reassign'")
        ).scalar_one()
        == 1
    )
    # same PBS again, and a backdated move that would orphan the existing measurement, are both rejected
    assert (
        client.post(
            f"{API}/network-assignments/reassign",
            headers=h,
            json={**body, "effective_from": "2026-04-01"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{API}/network-assignments/reassign",
            headers=h,
            json={**body, "effective_from": "2026-01-15"},
        ).status_code
        == 409
    )  # overlaps the later assignment


def test_backdated_reassignment_cannot_orphan_measurements(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    """Planner passes (single open-ended assignment) so the DB guard trigger is what blocks this."""
    h = admin(client, conn, seed)
    z = seed.zone()
    pa, pb = seed.pbs(z, "PA"), seed.pbs(z, "PB")
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, pa, "2026-01-01")
    seed.entry(a, f, pa, seed.user(), date="2026-02-01")
    r = client.post(
        f"{API}/network-assignments/reassign",
        headers=h,
        json={
            "feeder_id": f,
            "pbs_id": pb,
            "effective_from": "2026-01-15",
            "reason": "backdated attempt",
        },
    )
    assert r.status_code == 409 and "exclude existing measurements" in r.json()["error"]["message"]
    still = client.get(f"{API}/network-assignments/{a}", headers=h).json()
    assert still["effective_to"] is None  # nothing was changed


def test_zone_change_blocked_once_pbs_has_measurements(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    p = seed.pbs(za)
    assert (
        client.patch(f"{API}/pbs/{p}", json={"zone_id": zb}, headers=h).status_code == 200
    )  # no data yet
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2026-01-01")
    seed.entry(a, f, p, seed.user())
    r = client.patch(f"{API}/pbs/{p}", json={"zone_id": za}, headers=h)
    assert r.status_code == 409 and "Zone cannot change" in r.json()["error"]["message"]


# ---- zone search (Administration UX, phase 1) -------------------------------------------------------
def _zone(seed: Seed, code: str, name: str) -> int:
    return seed.one("INSERT INTO zones (code, name) VALUES (:c, :n) RETURNING id", c=code, n=name)


def _zone_codes(client: TestClient, h: dict[str, str], **params: object) -> tuple[list[str], int]:
    r = client.get(f"{API}/zones", params=params, headers=h)
    assert r.status_code == 200, r.text
    return [i["code"] for i in r.json()["items"]], r.json()["total"]


def test_zone_search_is_server_side_partial_and_case_insensitive(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    for code, name in (
        ("DHK-N", "Dhaka North"),
        ("DHK-S", "Dhaka South"),
        ("CTG", "Chattogram"),
        ("RAJ", "Rajshahi"),
    ):
        _zone(seed, code, name)
    h = admin(client, conn, seed)
    assert _zone_codes(client, h)[0] == ["CTG", "DHK-N", "DHK-S", "RAJ"]  # no q: unchanged
    assert _zone_codes(client, h, q="dhk") == (["DHK-N", "DHK-S"], 2)  # code, partial, lower case
    assert _zone_codes(client, h, q="CHATTO") == (["CTG"], 1)  # name, upper case
    assert _zone_codes(client, h, q="  south ") == (["DHK-S"], 1)  # trimmed
    assert _zone_codes(client, h, q="Sylhet") == ([], 0)  # no match
    assert _zone_codes(client, h, q="   ")[1] == 4  # blank = no filter
    # paging covers every match, not just the current page
    assert _zone_codes(client, h, q="a", limit=1, offset=0) == (["CTG"], 4)
    assert _zone_codes(client, h, q="a", limit=1, offset=3) == (["RAJ"], 4)
    assert client.get(f"{API}/zones", params={"q": "x" * 101}, headers=h).status_code == 422


def test_zone_search_treats_like_wildcards_literally(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    _zone(seed, "Z_1", "Ten % zone")
    _zone(seed, "Z21", "Other zone")
    h = admin(client, conn, seed)
    assert _zone_codes(client, h, q="_")[0] == ["Z_1"]  # not "any one character"
    assert _zone_codes(client, h, q="%")[0] == ["Z_1"]  # not "anything"
    assert _zone_codes(client, h, q="z_")[0] == ["Z_1"]
    assert _zone_codes(client, h, q="\\")[1] == 0  # a backslash is a plain character, not an escape


def test_zone_search_never_widens_pbs_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    za, zb = _zone(seed, "NORTH-A", "North A"), _zone(seed, "NORTH-B", "North B")
    pa = seed.pbs(za, "PA")
    seed.pbs(zb, "PB")
    h = headers_for(client, conn, seed, "PBS_ADMIN", "a@example.test", pa)
    assert _zone_codes(client, h, q="north") == (["NORTH-A"], 1)
    assert _zone_codes(client, h, q="NORTH-B") == ([], 0)


# ---- grid search (Administration UX, phase 2) -------------------------------------------------------
def _grid(
    client: TestClient,
    h: dict[str, str],
    code: str,
    name: str,
    district: str | None,
    lat: float | None = None,
    lon: float | None = None,
) -> int:
    r = client.post(
        f"{API}/grids",
        json={"code": code, "name": name, "district": district, "latitude": lat, "longitude": lon},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def _grid_codes(client: TestClient, h: dict[str, str], **params: object) -> tuple[list[str], int]:
    r = client.get(f"{API}/grids", params=params, headers=h)
    assert r.status_code == 200, r.text
    return [i["code"] for i in r.json()["items"]], r.json()["total"]


def test_grid_search_matches_code_name_and_district(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    _grid(client, h, "AGR-132", "Aminbazar 132kV", "Dhaka")
    _grid(client, h, "HAS-33", "Hasnabad", "Dhaka")
    _grid(client, h, "KLR-132", "Kalurghat", "Chattogram")
    _grid(client, h, "NEW-1", "New substation", None)  # no district yet
    assert _grid_codes(client, h)[0] == [
        "AGR-132",
        "HAS-33",
        "KLR-132",
        "NEW-1",
    ]  # no q: unchanged, code order
    assert _grid_codes(client, h, q="132") == (["AGR-132", "KLR-132"], 2)  # code, partial
    assert _grid_codes(client, h, q="HASNA") == (["HAS-33"], 1)  # name, case-insensitive
    assert _grid_codes(client, h, q="dhaka") == (["AGR-132", "HAS-33"], 2)  # district
    assert _grid_codes(client, h, q="chatto") == (["KLR-132"], 1)
    assert _grid_codes(client, h, q="substation") == (
        ["NEW-1"],
        1,
    )  # NULL district does not break the match
    assert _grid_codes(client, h, q="Sylhet") == ([], 0)
    assert _grid_codes(client, h, q="  ")[1] == 4  # blank = no filter
    assert _grid_codes(client, h, q="a", limit=2, offset=0) == (
        ["AGR-132", "HAS-33"],
        4,
    )  # every match counted, then paged
    assert _grid_codes(client, h, q="a", limit=2, offset=2) == (["KLR-132", "NEW-1"], 4)
    assert client.get(f"{API}/grids", params={"q": "x" * 101}, headers=h).status_code == 422


def test_grid_search_treats_like_wildcards_literally(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    _grid(client, h, "G_1", "Fifty % site", "Back\\slash")
    _grid(client, h, "G21", "Other site", "Plain")
    assert _grid_codes(client, h, q="_")[0] == ["G_1"]
    assert _grid_codes(client, h, q="%")[0] == ["G_1"]
    assert _grid_codes(client, h, q="\\")[0] == [
        "G_1"
    ]  # matches the literal backslash in the district only
    assert _grid_codes(client, h, q="g_")[0] == ["G_1"]


def test_grid_search_combines_with_the_location_filter(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    _grid(client, h, "DHK-A", "Dhaka A", "Dhaka", 23.80, 90.40)
    _grid(client, h, "DHK-B", "Dhaka B", "Dhaka", 23.81, 90.41)
    _grid(client, h, "CTG-A", "Ctg A", "Chattogram", 22.35, 91.80)  # far away
    _grid(client, h, "DHK-X", "Dhaka unplaced", "Dhaka")  # no point: never "near"
    near = {"near_lat": 23.80, "near_lon": 90.40, "radius_km": 10}
    assert _grid_codes(client, h, **near) == (["DHK-A", "DHK-B"], 2)  # near only, nearest first
    assert _grid_codes(client, h, **near, q="b") == (["DHK-B"], 1)  # both conditions
    assert _grid_codes(client, h, **near, q="ctg") == ([], 0)  # matches the text but is not near
    assert _grid_codes(client, h, q="dhaka")[1] == 3


def test_grid_search_never_widens_pbs_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, pb = seed.pbs(seed.zone("ZA"), "PA"), seed.pbs(seed.zone("ZB"), "PB")
    ga, gb = seed.grid("SUB-A"), seed.grid("SUB-B")
    seed.assignment(seed.feeder(ga, "FA"), pa, "2026-01-01")
    seed.assignment(seed.feeder(gb, "FB"), pb, "2026-01-01")
    h = headers_for(client, conn, seed, "PBS_ADMIN", "a@example.test", pa)
    assert _grid_codes(client, h, q="sub") == (["SUB-A"], 1)
    assert _grid_codes(client, h, q="SUB-B") == ([], 0)


# ---- PBS search and filters (Administration UX, phase 3) ---------------------------------------------
def _pbs(
    client: TestClient,
    h: dict[str, str],
    zone: int,
    code: str,
    name: str,
    district: str | None,
    active: bool = True,
) -> int:
    r = client.post(
        f"{API}/pbs",
        json={"zone_id": zone, "code": code, "name": name, "district": district},
        headers=h,
    )
    assert r.status_code == 201, r.text
    if not active:
        assert (
            client.patch(
                f"{API}/pbs/{r.json()['id']}", json={"is_active": False}, headers=h
            ).status_code
            == 200
        )
    return int(r.json()["id"])


def _pbs_codes(client: TestClient, h: dict[str, str], **params: object) -> tuple[list[str], int]:
    r = client.get(f"{API}/pbs", params=params, headers=h)
    assert r.status_code == 200, r.text
    return [i["code"] for i in r.json()["items"]], r.json()["total"]


def _pbs_world(client: TestClient, h: dict[str, str], seed: Seed) -> tuple[int, int]:
    zn, zs = _zone(seed, "ZN", "North zone"), _zone(seed, "ZS", "South zone")
    _pbs(client, h, zn, "DHK-1", "Dhaka PBS 1", "Dhaka")
    _pbs(client, h, zn, "DHK-2", "Dhaka PBS 2", "Dhaka", active=False)
    _pbs(client, h, zn, "GAZ-1", "Gazipur PBS 1", "Gazipur")
    _pbs(client, h, zs, "CTG-1", "Chattogram PBS 1", "Chattogram")
    _pbs(client, h, zs, "CTG-2", "Ctg Hill PBS", None, active=False)
    return zn, zs


def test_pbs_search_matches_code_name_and_district(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    _pbs_world(client, h, seed)
    assert _pbs_codes(client, h)[1] == 5  # no parameters: unchanged
    assert _pbs_codes(client, h, q="ctg") == (["CTG-1", "CTG-2"], 2)  # code, partial, lower case
    assert _pbs_codes(client, h, q="GAZIPUR") == (["GAZ-1"], 1)  # name / district, upper case
    assert _pbs_codes(client, h, q="chatto") == (["CTG-1"], 1)
    assert _pbs_codes(client, h, q="hill") == (["CTG-2"], 1)  # NULL district still matches by name
    assert _pbs_codes(client, h, q="sylhet") == ([], 0)
    assert (
        _pbs_codes(client, h, q="%")[1] == 0 and _pbs_codes(client, h, q="_")[1] == 0
    )  # wildcards are literal
    assert _pbs_codes(client, h, q="pbs", limit=2, offset=2) == (
        ["DHK-1", "DHK-2"],
        5,
    )  # every match counted, then paged
    assert client.get(f"{API}/pbs", params={"q": "x" * 101}, headers=h).status_code == 422


def test_pbs_status_and_zone_filters_combine_with_search(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    zn, zs = _pbs_world(client, h, seed)
    assert _pbs_codes(client, h, is_active="true") == (["CTG-1", "DHK-1", "GAZ-1"], 3)
    assert _pbs_codes(client, h, is_active="false") == (["CTG-2", "DHK-2"], 2)  # inactive only
    assert _pbs_codes(client, h, zone_id=zs) == (["CTG-1", "CTG-2"], 2)
    assert _pbs_codes(client, h, zone_id=zn, is_active="false") == (["DHK-2"], 1)
    assert _pbs_codes(client, h, zone_id=zn, is_active="true", q="dhaka") == (
        ["DHK-1"],
        1,
    )  # all three must hold
    assert _pbs_codes(client, h, zone_id=zs, q="dhaka") == ([], 0)
    for bad in ({"is_active": "maybe"}, {"zone_id": "north"}):
        assert client.get(f"{API}/pbs", params=bad, headers=h).status_code == 422


def test_pbs_filters_never_widen_scope(client: TestClient, conn: Connection, seed: Seed) -> None:
    h_admin = admin(client, conn, seed)
    zn, zs = _pbs_world(client, h_admin, seed)
    own = int(conn.execute(text("SELECT id FROM pbs WHERE code = 'DHK-1'")).scalar_one())
    h = headers_for(client, conn, seed, "PBS_REPORT_VIEWER", "v@example.test", own)
    assert _pbs_codes(client, h) == (["DHK-1"], 1)
    assert _pbs_codes(client, h, q="ctg") == ([], 0)
    assert _pbs_codes(client, h, zone_id=zs) == ([], 0)
    assert _pbs_codes(client, h, zone_id=zn, is_active="true", q="dhaka") == (
        ["DHK-1"],
        1,
    )  # a read-only user can filter
    assert _pbs_codes(client, h, is_active="false") == ([], 0)  # DHK-2 is in scope of nobody here


# ---- feeder search and filters (Administration UX, phase 4) -----------------------------------------
def _feeder(
    client: TestClient, h: dict[str, str], grid: int, code: str, name: str, active: bool = True
) -> int:
    r = client.post(f"{API}/feeders", json={"grid_id": grid, "code": code, "name": name}, headers=h)
    assert r.status_code == 201, r.text
    if not active:
        assert (
            client.patch(
                f"{API}/feeders/{r.json()['id']}", json={"is_active": False}, headers=h
            ).status_code
            == 200
        )
    return int(r.json()["id"])


def _feeder_codes(client: TestClient, h: dict[str, str], **params: object) -> tuple[list[str], int]:
    r = client.get(f"{API}/feeders", params=params, headers=h)
    assert r.status_code == 200, r.text
    return [i["code"] for i in r.json()["items"]], r.json()["total"]


def _feeder_world(client: TestClient, h: dict[str, str], seed: Seed) -> tuple[int, int]:
    ga, gb = seed.grid("GA"), seed.grid("GB")
    _feeder(client, h, ga, "F-01", "Mirpur 1")
    _feeder(client, h, ga, "F-02", "Mirpur 2", active=False)
    _feeder(client, h, ga, "F_X", "Ten % feeder")
    _feeder(client, h, gb, "F-01", "Kalurghat 1")  # same code in another grid
    _feeder(client, h, gb, "K-09", "Port", active=False)
    return ga, gb


def test_feeder_search_matches_code_and_name(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    _feeder_world(client, h, seed)
    assert _feeder_codes(client, h) == (
        ["F-01", "F-02", "F_X", "F-01", "K-09"],
        5,
    )  # no parameters: grid, code order
    assert _feeder_codes(client, h, q="f-0")[1] == 3  # code, partial, lower case
    assert _feeder_codes(client, h, q="MIRPUR") == (["F-01", "F-02"], 2)  # name, upper case
    assert _feeder_codes(client, h, q="port") == (["K-09"], 1)
    assert _feeder_codes(client, h, q="sylhet") == ([], 0)
    assert _feeder_codes(client, h, q="_") == (["F_X"], 1)  # wildcards are literal
    assert _feeder_codes(client, h, q="%") == (["F_X"], 1)
    assert _feeder_codes(client, h, q="\\")[1] == 0
    assert _feeder_codes(client, h, q="f", limit=2, offset=2) == (
        ["F_X", "F-01"],
        4,
    )  # 4 matches (not K-09 Port), then paged
    assert client.get(f"{API}/feeders", params={"q": "x" * 101}, headers=h).status_code == 422


def test_feeder_grid_and_status_filters_combine_with_search(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = admin(client, conn, seed)
    ga, gb = _feeder_world(client, h, seed)
    assert _feeder_codes(client, h, grid_id=gb) == (["F-01", "K-09"], 2)
    assert _feeder_codes(client, h, is_active="false") == (["F-02", "K-09"], 2)  # inactive only
    assert _feeder_codes(client, h, is_active="true")[1] == 3
    assert _feeder_codes(client, h, grid_id=ga, is_active="true", q="mirpur") == (["F-01"], 1)
    assert _feeder_codes(client, h, grid_id=gb, q="mirpur") == ([], 0)
    for bad in ({"is_active": "maybe"}, {"grid_id": "ga"}):
        assert client.get(f"{API}/feeders", params=bad, headers=h).status_code == 422


def test_feeder_filters_never_widen_scope(client: TestClient, conn: Connection, seed: Seed) -> None:
    pa, pb = seed.pbs(seed.zone("ZA"), "PA"), seed.pbs(seed.zone("ZB"), "PB")
    g = seed.grid("GS")
    seed.assignment(seed.feeder(g, "OWN-1"), pa, "2026-01-01")
    seed.assignment(seed.feeder(g, "OTHER-1"), pb, "2026-01-01")
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    assert _feeder_codes(client, h, grid_id=g) == (["OWN-1"], 1)
    assert _feeder_codes(client, h, q="other") == ([], 0)
    assert _feeder_codes(client, h, grid_id=g, is_active="true", q="1") == (
        ["OWN-1"],
        1,
    )  # a read-only user can filter


# ---- assignment search and grid filter (Administration UX, phase 5) ---------------------------------
_RENAME = {
    "pbs": text("UPDATE pbs SET name = :n WHERE id = :i"),
    "feeders": text("UPDATE feeders SET name = :n WHERE id = :i"),
}


def _named(seed: Seed, table: str, row_id: int, name: str) -> None:
    seed.c.execute(_RENAME[table], {"n": name, "i": row_id})


def _asg(client: TestClient, h: dict[str, str], **params: object) -> tuple[list[int], int]:
    r = client.get(f"{API}/network-assignments", params=params, headers=h)
    assert r.status_code == 200, r.text
    return [i["id"] for i in r.json()["items"]], r.json()["total"]


def _assignment_world(seed: Seed) -> dict[str, int]:
    """Two grids, three feeders, two PBS; feeder MIR-1 moved from PBS DPS to GPS on 2026-04-01."""
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    dps, gps = seed.pbs(za, "DPS"), seed.pbs(zb, "GPS")
    _named(seed, "pbs", dps, "Dhaka Palli Samity")
    _named(seed, "pbs", gps, "Gazipur Palli Samity")
    g_agr, g_klr = seed.grid("AGR"), seed.grid("KLR")
    mir, port, x = (
        seed.feeder(g_agr, "MIR-1"),
        seed.feeder(g_klr, "PRT-2"),
        seed.feeder(g_klr, "X_9"),
    )
    _named(seed, "feeders", mir, "Mirpur")
    _named(seed, "feeders", port, "Port road")
    _named(seed, "feeders", x, "Ten % feeder")
    return {
        "dps": dps,
        "gps": gps,
        "g_agr": g_agr,
        "g_klr": g_klr,
        "mir": mir,
        "port": port,
        "mir_old": seed.assignment(mir, dps, "2026-01-01", "2026-03-31"),
        "mir_new": seed.assignment(mir, gps, "2026-04-01"),
        "port_a": seed.assignment(port, dps, "2026-01-01"),
        "x_a": seed.assignment(x, gps, "2026-01-01"),
    }


def test_assignment_search_covers_every_field_once(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _assignment_world(seed)
    h = admin(client, conn, seed)
    everything = [w["mir_old"], w["mir_new"], w["port_a"], w["x_a"]]
    assert _asg(client, h) == (everything, 4)  # no parameters: feeder, start order
    assert _asg(client, h, q="mir-") == ([w["mir_old"], w["mir_new"]], 2)  # feeder code
    assert _asg(client, h, q="PORT ROAD") == ([w["port_a"]], 1)  # feeder name, case-insensitive
    assert _asg(client, h, q="klr") == ([w["port_a"], w["x_a"]], 2)  # grid code
    assert _asg(client, h, q="dps") == ([w["mir_old"], w["port_a"]], 2)  # PBS code
    assert _asg(client, h, q="gazipur") == ([w["mir_new"], w["x_a"]], 2)  # PBS name
    # "r" is in feeder code/name, grid code AND PBS name for most rows: each assignment still appears once
    ids, total = _asg(client, h, q="r")
    assert ids == everything and total == 4
    assert _asg(client, h, q="r", limit=3, offset=0) == (
        everything[:3],
        4,
    )  # totals and pages are per assignment
    assert _asg(client, h, q="r", limit=3, offset=3) == (everything[3:], 4)
    assert _asg(client, h, q="sylhet") == ([], 0)
    assert _asg(client, h, q="  ")[1] == 4


def test_assignment_search_wildcards_and_validation(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _assignment_world(seed)
    h = admin(client, conn, seed)
    assert _asg(client, h, q="_") == ([w["x_a"]], 1)
    assert _asg(client, h, q="%") == ([w["x_a"]], 1)
    assert _asg(client, h, q="\\") == ([], 0)
    for bad in ({"q": "x" * 101}, {"grid_id": "agr"}):
        assert client.get(f"{API}/network-assignments", params=bad, headers=h).status_code == 422


def test_assignment_grid_filter_combines_with_search_pbs_and_as_of(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _assignment_world(seed)
    h = admin(client, conn, seed)
    assert _asg(client, h, grid_id=w["g_agr"]) == ([w["mir_old"], w["mir_new"]], 2)
    assert _asg(client, h, grid_id=w["g_klr"], pbs_id=w["dps"]) == ([w["port_a"]], 1)
    assert _asg(client, h, grid_id=w["g_agr"], as_of="2026-02-15") == ([w["mir_old"]], 1)
    assert _asg(
        client, h, grid_id=w["g_agr"], as_of="2026-05-01", q="gazipur", pbs_id=w["gps"]
    ) == ([w["mir_new"]], 1)
    assert _asg(client, h, grid_id=w["g_agr"], q="port") == ([], 0)
    assert _asg(client, h, grid_id=w["g_klr"], feeder_id=w["mir"]) == ([], 0)
    # the Reassign dialog's history lookup (feeder_id alone, limit 200) is unchanged: every period of that feeder
    assert _asg(client, h, feeder_id=w["mir"], limit=200) == ([w["mir_old"], w["mir_new"]], 2)


def test_assignment_search_never_widens_pbs_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    w = _assignment_world(seed)
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", w["dps"])
    assert _asg(client, h) == ([w["mir_old"], w["port_a"]], 2)
    assert _asg(client, h, q="gazipur") == ([], 0)  # another PBS's name finds nothing
    assert _asg(client, h, q="mir") == ([w["mir_old"]], 1)  # MIR-1's GPS period stays hidden
    assert _asg(client, h, grid_id=w["g_klr"]) == (
        [w["port_a"]],
        1,
    )  # X_9 (GPS) on the same grid stays hidden
    assert _asg(client, h, feeder_id=w["mir"], limit=200) == ([w["mir_old"]], 1)
    r = client.get(f"{API}/network-assignments", params={"pbs_id": w["gps"], "q": "mir"}, headers=h)
    assert r.status_code == 404  # unchanged: a filter cannot widen scope
