"""G3: near-a-point filtering of PBS and grids with PostGIS ST_DWithin, through the HTTP API."""

from fastapi.testclient import TestClient
from sqlalchemy import Connection

from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

API = "/api/v1"
DHAKA = (23.8103, 90.4125)
SAVAR = (23.8583, 90.2667)  # about 16 km from the Dhaka point
CHITTAGONG = (22.3569, 91.7832)  # about 215 km from the Dhaka point


def make_pbs(
    client: TestClient, h: dict[str, str], zone: int, code: str, point: tuple[float, float] | None
) -> int:
    body: dict[str, object] = {"zone_id": zone, "code": code, "name": f"PBS {code}"}
    if point:
        body.update(latitude=point[0], longitude=point[1])
    r = client.post(f"{API}/pbs", json=body, headers=h)
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def near(lat: float, lon: float, km: float) -> str:
    return f"near_lat={lat}&near_lon={lon}&radius_km={km}"


def test_pbs_within_radius_nearest_first_and_unlocated_pbs_never_match(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "g3@example.test")
    zone = seed.zone("G3")
    make_pbs(client, h, zone, "FAR", CHITTAGONG)
    make_pbs(client, h, zone, "MID", SAVAR)
    make_pbs(client, h, zone, "NEAR", DHAKA)
    make_pbs(client, h, zone, "NOLOC", None)
    codes = lambda q: [i["code"] for i in client.get(f"{API}/pbs?{q}", headers=h).json()["items"]]  # noqa: E731
    assert codes(near(*DHAKA, 5)) == ["NEAR"]
    assert codes(near(*DHAKA, 50)) == ["NEAR", "MID"]  # nearest first
    assert codes(near(*DHAKA, 300)) == ["NEAR", "MID", "FAR"]
    assert "NOLOC" not in codes(near(*DHAKA, 500))  # unknown location is never guessed
    assert set(codes("")) == {"FAR", "MID", "NEAR", "NOLOC"}  # without the filter nothing changes
    body = client.get(f"{API}/pbs?{near(*DHAKA, 300)}&limit=2&offset=1", headers=h).json()
    assert body["total"] == 3 and [i["code"] for i in body["items"]] == ["MID", "FAR"]


def test_the_radius_is_in_kilometres_not_degrees(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "g3b@example.test")
    zone = seed.zone("G3B")
    make_pbs(client, h, zone, "SAV", SAVAR)

    def codes(km):
        return [
            i["code"]
            for i in client.get(f"{API}/pbs?{near(*DHAKA, km)}", headers=h).json()["items"]
        ]

    assert codes(10) == [] and codes(20) == ["SAV"]  # ~16 km away


def test_near_combines_with_zone_filter_and_respects_scope(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "g3c@example.test")
    za, zb = seed.zone("G3Z1"), seed.zone("G3Z2")
    pa = make_pbs(client, su, za, "ZA", DHAKA)
    make_pbs(client, su, zb, "ZB", DHAKA)
    assert [
        i["code"]
        for i in client.get(f"{API}/pbs?{near(*DHAKA, 5)}&zone_id={za}", headers=su).json()["items"]
    ] == ["ZA"]
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "g3op@example.test", pa)
    assert [
        i["code"] for i in client.get(f"{API}/pbs?{near(*DHAKA, 5)}", headers=op).json()["items"]
    ] == ["ZA"]  # own PBS only


def test_grids_support_the_same_filter(client: TestClient, conn: Connection, seed: Seed) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "g3g@example.test")
    for code, point in (("GN", DHAKA), ("GF", CHITTAGONG), ("GX", None)):
        body: dict[str, object] = {"code": code, "name": f"Grid {code}"}
        if point:
            body.update(latitude=point[0], longitude=point[1])
        assert client.post(f"{API}/grids", json=body, headers=h).status_code == 201
    codes = lambda q: [i["code"] for i in client.get(f"{API}/grids?{q}", headers=h).json()["items"]]  # noqa: E731
    assert codes(near(*DHAKA, 10)) == ["GN"] and codes(near(*DHAKA, 300)) == ["GN", "GF"]


def test_invalid_near_parameters_are_rejected(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    h = headers_for(client, conn, seed, "SUPER_ADMIN", "g3v@example.test")
    for q in (
        "near_lat=23.8&near_lon=90.4",
        "radius_km=5",
        "near_lat=95&near_lon=90&radius_km=5",
        "near_lat=23&near_lon=190&radius_km=5",
        "near_lat=23&near_lon=90&radius_km=0",
        "near_lat=23&near_lon=90&radius_km=501",
        "near_lat=abc&near_lon=90&radius_km=5",
    ):
        assert client.get(f"{API}/pbs?{q}", headers=h).status_code == 422, q
        assert client.get(f"{API}/grids?{q}", headers=h).status_code == 422, q
