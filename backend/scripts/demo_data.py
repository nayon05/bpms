"""PURE description of the synthetic DEMO dataset (no database, no third-party imports).

Everything here is invented for developing and demonstrating the application. It says
NOTHING about real feeders, PBS, demand, or forecast accuracy, and it must never be loaded
into a database that holds real data (see `check_environment`).

Deliberate modelling choices:
* The four measured columns are generated INDEPENDENTLY. No identity such as
  demand = received + local + loadshed is built in, because the business has not confirmed
  how demand is defined.
* Grid DEMO-G1 has feeders that serve PBS in TWO zones, and one feeder is reassigned
  part-way through the history, so grid/zone reports and historical attribution have
  something non-trivial to show.
* A few hours (and one whole feeder-day) are missing on purpose, and recent days are left
  DRAFT/SUBMITTED, so completeness and the workflow screens have something to show.
"""

from __future__ import annotations

import math
import random
import secrets
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

LOCAL_DB_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "db"})
EMAIL_DOMAIN = "demo.invalid"  # reserved by RFC 2606: can never be a real mailbox


def check_environment(env: Mapping[str, str], database_url: str) -> list[str]:
    """Reasons the seed must refuse to run (empty list = allowed).

    Requires APP_ENV=development to be set EXPLICITLY in the process environment (the
    application's own default is 'development', so trusting the parsed setting would let a
    forgotten variable authorise seeding), and a local database host.
    """
    problems: list[str] = []
    app_env = env.get("APP_ENV")
    if app_env != "development":
        shown = "not set" if app_env is None else repr(app_env)
        problems.append(
            "APP_ENV must be explicitly set to 'development' in the process environment "
            f"(it is {shown}); setting it only in .env is not enough"
        )
    try:
        host = (urlsplit(database_url).hostname or "").lower()
    except ValueError:
        host = ""
    if host not in LOCAL_DB_HOSTS:
        problems.append(
            f"the database host {host or '(unreadable)'!r} is not a local development host "
            f"({', '.join(sorted(LOCAL_DB_HOSTS))})"
        )
    return problems


# ---------------------------------------------------------------------------- specs


@dataclass(frozen=True)
class ZoneSpec:
    key: str
    code: str
    name: str


@dataclass(frozen=True)
class PbsSpec:
    key: str
    code: str
    name: str
    zone_key: str
    district: str


@dataclass(frozen=True)
class GridSpec:
    key: str
    code: str
    name: str
    district: str


@dataclass(frozen=True)
class FeederSpec:
    key: str
    grid_key: str
    code: str
    name: str
    base_mw: float


@dataclass(frozen=True)
class AssignmentSpec:
    key: str
    feeder_key: str
    pbs_key: str
    effective_from: date
    effective_to: date | None  # inclusive; None = open-ended


@dataclass(frozen=True)
class UserSpec:
    key: str
    email: str
    full_name: str
    role: str
    pbs_key: str | None


@dataclass(frozen=True)
class GeoSpec:
    """Opt-in placeholder geography for demonstrating the map.

    Synthetic positions, NOT real office or site locations.
    """

    kind: str  # "PBS" | "GRID"
    key: str
    lon: float
    lat: float
    polygon_wkt: str | None  # MULTIPOLYGON in lon/lat order (SRID applied by caller)


@dataclass
class Plan:
    today: date
    days: int
    start: date
    zones: list[ZoneSpec] = field(default_factory=list)
    pbs: list[PbsSpec] = field(default_factory=list)
    grids: list[GridSpec] = field(default_factory=list)
    feeders: list[FeederSpec] = field(default_factory=list)
    assignments: list[AssignmentSpec] = field(default_factory=list)
    users: list[UserSpec] = field(default_factory=list)
    geography: list[GeoSpec] = field(default_factory=list)
    missing_feeder_days: frozenset[tuple[str, date]] = frozenset()


def _square_wkt(lon: float, lat: float, half: float) -> str:
    ring = [
        (lon - half, lat - half),
        (lon + half, lat - half),
        (lon + half, lat + half),
        (lon - half, lat + half),
        (lon - half, lat - half),
    ]
    return "MULTIPOLYGON(((" + ", ".join(f"{x:.6f} {y:.6f}" for x, y in ring) + ")))"


def build_plan(today: date, days: int = 70) -> Plan:
    if days < 7 or days > 400:
        raise ValueError("days must be between 7 and 400")
    start = today - timedelta(days=days)
    boundary = start + timedelta(days=days // 2)  # one feeder is reassigned half-way through
    day_before = boundary - timedelta(days=1)
    p = Plan(today=today, days=days, start=start)
    p.zones = [
        ZoneSpec("Z1", "DEMO-Z1", "DEMO Zone North"),
        ZoneSpec("Z2", "DEMO-Z2", "DEMO Zone South"),
    ]
    p.pbs = [
        PbsSpec("P1", "DEMO-P1", "DEMO PBS One", "Z1", "Demo District A"),
        PbsSpec("P2", "DEMO-P2", "DEMO PBS Two", "Z1", "Demo District B"),
        PbsSpec("P3", "DEMO-P3", "DEMO PBS Three", "Z2", "Demo District C"),
    ]
    p.grids = [
        GridSpec("G1", "DEMO-G1", "DEMO Grid One", "Demo District A"),
        GridSpec("G2", "DEMO-G2", "DEMO Grid Two", "Demo District B"),
    ]
    p.feeders = [
        FeederSpec("G1F1", "G1", "F1", "DEMO G1 Feeder 1", 6.0),
        FeederSpec("G1F2", "G1", "F2", "DEMO G1 Feeder 2", 4.5),
        FeederSpec("G1F3", "G1", "F3", "DEMO G1 Feeder 3", 5.0),
        FeederSpec("G1F4", "G1", "F4", "DEMO G1 Feeder 4", 3.5),
        FeederSpec("G2F1", "G2", "F1", "DEMO G2 Feeder 1", 7.0),
        FeederSpec("G2F2", "G2", "F2", "DEMO G2 Feeder 2", 2.5),
    ]
    p.assignments = [
        AssignmentSpec("A-G1F1", "G1F1", "P1", start, None),
        AssignmentSpec("A-G1F2", "G1F2", "P1", start, None),
        AssignmentSpec("A-G1F3", "G1F3", "P3", start, None),  # same Grid, OTHER zone
        AssignmentSpec("A-G1F4-old", "G1F4", "P2", start, day_before),  # ends the day before ...
        AssignmentSpec("A-G1F4-new", "G1F4", "P3", boundary, None),  # ... the next starts
        AssignmentSpec("A-G2F1", "G2F1", "P2", start, None),
        AssignmentSpec("A-G2F2", "G2F2", "P3", start, None),
    ]
    p.users = [
        UserSpec("admin", f"demo.admin@{EMAIL_DOMAIN}", "DEMO Super Admin", "SUPER_ADMIN", None)
    ]
    for pb in p.pbs:
        n = pb.key.lower()
        p.users.append(
            UserSpec(
                f"admin-{pb.key}",
                f"demo.{n}.admin@{EMAIL_DOMAIN}",
                f"DEMO {pb.key} Admin",
                "PBS_ADMIN",
                pb.key,
            )
        )
        p.users.append(
            UserSpec(
                f"operator-{pb.key}",
                f"demo.{n}.operator@{EMAIL_DOMAIN}",
                f"DEMO {pb.key} Operator",
                "PBS_OPERATOR",
                pb.key,
            )
        )
    p.users.append(
        UserSpec(
            "viewer-P1",
            f"demo.p1.viewer@{EMAIL_DOMAIN}",
            "DEMO P1 Viewer",
            "PBS_REPORT_VIEWER",
            "P1",
        )
    )
    p.geography = [
        GeoSpec("PBS", "P1", 90.40, 23.80, _square_wkt(90.40, 23.80, 0.15)),
        GeoSpec("PBS", "P2", 91.87, 24.90, None),
        GeoSpec("PBS", "P3", 91.83, 22.34, None),
        GeoSpec("GRID", "G1", 90.50, 23.90, _square_wkt(90.50, 23.90, 0.002)),
        GeoSpec("GRID", "G2", 90.37, 22.70, None),
    ]
    p.missing_feeder_days = frozenset({("G1F2", start + timedelta(days=days // 3))})
    return p


def assignment_for(plan: Plan, feeder_key: str, day: date) -> AssignmentSpec | None:
    """The assignment effective on `day` (inclusive bounds), never the 'current' one."""
    for a in plan.assignments:
        if a.feeder_key != feeder_key or a.effective_from > day:
            continue
        if a.effective_to is None or day <= a.effective_to:
            return a
    return None


def status_for_age(age_days: int) -> str:
    """Yesterday DRAFT, the day before SUBMITTED, then APPROVED; the oldest days LOCKED."""
    if age_days <= 1:
        return "DRAFT"
    if age_days == 2:
        return "SUBMITTED"
    return "LOCKED" if age_days >= 61 else "APPROVED"


# ---------------------------------------------------------------------------- entries


@dataclass(frozen=True)
class EntryRow:
    assignment_key: str
    feeder_key: str
    pbs_key: str
    entry_date: date
    entry_hour: int
    received_from_grid_mw: Decimal
    local_generation_mw: Decimal
    loadshed_mw: Decimal
    demand_mw: Decimal
    status: str


def _q(x: float) -> Decimal:
    return Decimal(f"{max(x, 0.0):.3f}")


def _bump(hour: int, start: int, width: int) -> float:
    """One half-sine over [start, start + width]; exactly 0 outside it (sin alone is periodic)."""
    x = (hour - start) / width
    return math.sin(math.pi * x) if 0.0 <= x <= 1.0 else 0.0


def _shape(hour: int) -> float:
    """Load shape: night trough (0.62), daytime shoulder, evening peak (synthetic)."""
    return 0.62 + 0.22 * _bump(hour, 5, 14) + 0.30 * _bump(hour, 16, 8)


def iter_entries(
    plan: Plan,
    seed: int = 20260101,
    missing_hour_rate: float = 0.02,
) -> Iterator[EntryRow]:
    """Deterministic for a given (plan, seed): same rows, same order."""
    rng = random.Random(seed)  # noqa: S311 - synthetic demo data, not a security context
    for offset in range(plan.days):
        day = plan.start + timedelta(days=offset)
        age = (plan.today - day).days
        if age < 1:
            continue  # nothing for today or the future
        weekend_factor = 0.88 if day.weekday() >= 5 else 1.0
        for f in plan.feeders:  # fixed order keeps the RNG stream stable
            a = assignment_for(plan, f.key, day)
            if a is None or (f.key, day) in plan.missing_feeder_days:
                continue
            for hour in range(24):
                if rng.random() < missing_hour_rate:
                    continue
                noise = 1 + rng.gauss(0, 0.03)
                demand = f.base_mw * _shape(hour) * weekend_factor * noise
                # Independent draws: NO identity between the columns is implied.
                received = demand * rng.uniform(0.80, 0.95)
                local = demand * rng.uniform(0.02, 0.08)
                shed = demand * rng.uniform(0.0, 0.05) if rng.random() < 0.03 else 0.0
                yield EntryRow(
                    a.key,
                    f.key,
                    a.pbs_key,
                    day,
                    hour,
                    _q(received),
                    _q(local),
                    _q(shed),
                    _q(demand),
                    status_for_age(age),
                )


def summarize(plan: Plan) -> dict[str, int]:
    return {
        "zones": len(plan.zones),
        "pbs": len(plan.pbs),
        "grids": len(plan.grids),
        "feeders": len(plan.feeders),
        "assignments": len(plan.assignments),
        "users": len(plan.users),
        "days": plan.days,
    }


def generate_password() -> str:
    """Random, policy-compliant (>= 12 chars). Printed once by the seed, never stored."""
    return secrets.token_urlsafe(18)
