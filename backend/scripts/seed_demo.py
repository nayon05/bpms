"""Seed SYNTHETIC demo data for development and end-to-end tests.

Usage (from backend/), after `alembic upgrade head`, against a throwaway DEVELOPMENT database:

    PowerShell:  $env:APP_ENV = "development"; uv run python -m scripts.seed_demo
    bash:        APP_ENV=development uv run python -m scripts.seed_demo

    --days N                history length (7..400, default 70)
    --dry-run               print what would be created; touches nothing, needs no database
    --with-demo-geography   also add placeholder map positions/areas (SYNTHETIC, not real)
    --approve-demo-target   approve the demo target definition (default: it stays a DRAFT)

Safety: refuses unless APP_ENV=development is set explicitly in the process environment AND
the database host is local. It only ever INSERTS (the single exceptions are two guarded
UPDATEs of rows it has just created: optional geography and optional demo-target approval);
it never deletes, and refuses if DEMO data is already present (start from a fresh development
database instead). Passwords are random, printed once, and stored only as hashes.

The demo target definition is labelled DEMO / synthetic. It is NOT a business-approved
demand definition.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import app.models  # noqa: F401  (registers all ORM tables on Base.metadata)
from app.ml.target import OFFICIAL_DEMAND_SEMANTICS, OFFICIAL_DEMAND_SPEC
from scripts import demo_data as demo

# execute(sql, params) -> rows. `params` is a dict (one statement) or a list of dicts (executemany).
Execute = Callable[[str, Any], list[tuple[Any, ...]]]

REQUIRED_ROLES = ("SUPER_ADMIN", "PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER")
DEMO_PREFIX = "DEMO-%"
TARGET_NAME = "DEMO-synthetic-demand"
TARGET_DESCRIPTION = (
    "DEMO ONLY: the official demand formula (local generation + received from grid + load shed + loss) over SYNTHETIC "
    "data, for exercising the pipeline. This is NOT a business-approved definition or data set."
)
TARGET_APPROVAL_NOTE = "DEMO ONLY: synthetic data, not a business decision (scripts.seed_demo)."
CHUNK = 2000


class SeedRefused(Exception):
    """The seed must not proceed (existing demo data, missing roles). Nothing was written."""


@dataclass
class SeedOptions:
    with_geography: bool = False
    approve_target: bool = False
    seed: int = 20260101


@dataclass
class SeedResult:
    counts: dict[str, int] = field(default_factory=dict)
    credentials: list[tuple[str, str, str]] = field(default_factory=list)  # email, role, password
    target_id: int | None = None


def _one_id(rows: Sequence[tuple[Any, ...]], what: str) -> int:
    if len(rows) != 1:
        raise RuntimeError(f"expected exactly one id back when inserting {what}, got {len(rows)}")
    return int(rows[0][0])


# The synthetic rows model HISTORICAL data with operator-entered demand, so they are inserted as ENTERED (DEM-1, migration
# 0037; new rows default to DERIVED and refuse a written demand_mw). The application itself never writes ENTERED.
_ENTRY_SQL = (
    "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, "
    "received_from_grid_mw, local_generation_mw, loadshed_mw, demand_mw, demand_source, status, entered_by, "
    "submitted_by, submitted_at, approved_by, approved_at) VALUES (:assignment_id, :feeder_id, "
    ":pbs_id, :entry_date, :entry_hour, :received, :local, :shed, :demand, 'ENTERED', :status, :entered_by, "
    ":submitted_by, :submitted_at, :approved_by, :approved_at)"
)
_TARGET_SQL = (
    "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, "
    "feeder_aggregation, eligible_statuses, timezone, status, created_by) VALUES (:name, 1, "
    ":description, :semantics, CAST(:spec AS jsonb), 'SUM', CAST(:eligible AS text[]), "
    "'Asia/Dhaka', 'DRAFT', :created_by) RETURNING id"
)
_APPROVE_SQL = (
    "UPDATE ml_target_definitions SET status = 'APPROVED', hour_convention = 'HOUR_BEGINNING', "
    "approved_by = :by, approved_at = :at, approval_note = :note "
    "WHERE id = :id AND status = 'DRAFT'"
)


def _refuse_if_unsuitable(execute: Execute) -> None:
    sql = "SELECT name FROM roles WHERE name = ANY(:names)"
    roles = {r[0] for r in execute(sql, {"names": list(REQUIRED_ROLES)})}
    missing = [r for r in REQUIRED_ROLES if r not in roles]
    if missing:
        raise SeedRefused(
            f"roles are missing ({', '.join(missing)}); run `alembic upgrade head` first"
        )
    zones = execute("SELECT code FROM zones WHERE code LIKE :p LIMIT 1", {"p": DEMO_PREFIX})
    users = execute(
        "SELECT email FROM users WHERE lower(email) LIKE :p LIMIT 1",
        {"p": f"%@{demo.EMAIL_DOMAIN}"},
    )
    if zones or users:
        raise SeedRefused(
            "demo data is already present. This script never deletes anything; "
            "use a fresh development database for a clean start"
        )


def seed_database(
    execute: Execute,
    plan: demo.Plan,
    options: SeedOptions,
    *,
    hash_password: Callable[[str], str],
    now: datetime,
    write_audit: Callable[[int, dict[str, Any]], None],
) -> SeedResult:
    """Write the plan through `execute`; the caller owns the transaction (commit/rollback)."""
    _refuse_if_unsuitable(execute)  # nothing has been written if this raises

    result = SeedResult()
    zone_id: dict[str, int] = {}
    pbs_id: dict[str, int] = {}
    grid_id: dict[str, int] = {}
    feeder_id: dict[str, int] = {}
    assignment_id: dict[str, int] = {}
    user_id: dict[str, int] = {}

    for z in plan.zones:
        zone_id[z.key] = _one_id(
            execute(
                "INSERT INTO zones (code, name) VALUES (:code, :name) RETURNING id",
                {"code": z.code, "name": z.name},
            ),
            f"zone {z.code}",
        )
    for p in plan.pbs:
        pbs_id[p.key] = _one_id(
            execute(
                "INSERT INTO pbs (zone_id, code, name, district) "
                "VALUES (:zone_id, :code, :name, :district) RETURNING id",
                {
                    "zone_id": zone_id[p.zone_key],
                    "code": p.code,
                    "name": p.name,
                    "district": p.district,
                },
            ),
            f"pbs {p.code}",
        )

    for u in plan.users:
        password = demo.generate_password()
        uid = _one_id(
            execute(
                "INSERT INTO users (email, full_name, password_hash, pbs_id) "
                "VALUES (:email, :full_name, :hash, :pbs_id) RETURNING id",
                {
                    "email": u.email,
                    "full_name": u.full_name,
                    "hash": hash_password(password),
                    "pbs_id": pbs_id[u.pbs_key] if u.pbs_key else None,
                },
            ),
            f"user {u.email}",
        )
        execute(
            "INSERT INTO user_roles (user_id, role_id) "
            "SELECT :uid, id FROM roles WHERE name = :role",
            {"uid": uid, "role": u.role},
        )
        user_id[u.key] = uid
        result.credentials.append((u.email, u.role, password))
    admin_id = user_id["admin"]

    for g in plan.grids:
        grid_id[g.key] = _one_id(
            execute(
                "INSERT INTO grids (code, name, district) "
                "VALUES (:code, :name, :district) RETURNING id",
                {"code": g.code, "name": g.name, "district": g.district},
            ),
            f"grid {g.code}",
        )
    for f in plan.feeders:
        feeder_id[f.key] = _one_id(
            execute(
                "INSERT INTO feeders (grid_id, code, name) "
                "VALUES (:grid_id, :code, :name) RETURNING id",
                {"grid_id": grid_id[f.grid_key], "code": f.code, "name": f.name},
            ),
            f"feeder {f.key}",
        )
    for a in sorted(plan.assignments, key=lambda a: (a.feeder_key, a.effective_from)):
        assignment_id[a.key] = _one_id(
            execute(
                "INSERT INTO feeder_pbs_assignments "
                "(feeder_id, pbs_id, effective_from, effective_to, created_by) "
                "VALUES (:feeder_id, :pbs_id, :effective_from, :effective_to, :created_by) "
                "RETURNING id",
                {
                    "feeder_id": feeder_id[a.feeder_key],
                    "pbs_id": pbs_id[a.pbs_key],
                    "effective_from": a.effective_from,
                    "effective_to": a.effective_to,
                    "created_by": admin_id,
                },
            ),
            f"assignment {a.key}",
        )

    total = _insert_entries(execute, plan, options, user_id, assignment_id, feeder_id, pbs_id)

    if options.with_geography:
        _insert_geography(execute, plan, pbs_id, grid_id)

    result.target_id = _one_id(
        execute(
            _TARGET_SQL,
            {
                "name": TARGET_NAME,
                "description": TARGET_DESCRIPTION,
                # DEM-1: never demand_mw (it mixes entered and derived values); the same spec as the official target
                "spec": json.dumps(OFFICIAL_DEMAND_SPEC),
                "semantics": OFFICIAL_DEMAND_SEMANTICS,
                "eligible": ["APPROVED", "CORRECTED", "LOCKED"],
                "created_by": admin_id,
            },
        ),
        "demo target definition",
    )
    if options.approve_target:
        execute(
            _APPROVE_SQL,
            {"by": admin_id, "at": now, "note": TARGET_APPROVAL_NOTE, "id": result.target_id},
        )

    result.counts = {**demo.summarize(plan), "entries": total}
    write_audit(
        admin_id,
        {
            "counts": result.counts,
            "with_geography": options.with_geography,
            "target_approved": options.approve_target,
            "synthetic": True,
        },
    )
    return result


def _insert_entries(
    execute: Execute,
    plan: demo.Plan,
    options: SeedOptions,
    user_id: dict[str, int],
    assignment_id: dict[str, int],
    feeder_id: dict[str, int],
    pbs_id: dict[str, int],
) -> int:
    """Bulk insert. Workflow metadata matches the status: SUBMITTED has a submitter,
    APPROVED/LOCKED also an approver of the same PBS, DRAFT has neither."""
    tz = ZoneInfo("Asia/Dhaka")
    batch: list[dict[str, Any]] = []
    total = 0
    for r in demo.iter_entries(plan, options.seed):
        submitted = r.status in ("SUBMITTED", "APPROVED", "LOCKED")
        approved = r.status in ("APPROVED", "LOCKED")
        next_day = datetime.combine(r.entry_date + timedelta(days=1), time(8, 0), tzinfo=tz)
        operator = user_id[f"operator-{r.pbs_key}"]
        batch.append(
            {
                "assignment_id": assignment_id[r.assignment_key],
                "feeder_id": feeder_id[r.feeder_key],
                "pbs_id": pbs_id[r.pbs_key],
                "entry_date": r.entry_date,
                "entry_hour": r.entry_hour,
                "received": r.received_from_grid_mw,
                "local": r.local_generation_mw,
                "shed": r.loadshed_mw,
                "demand": r.demand_mw,
                "status": r.status,
                "entered_by": operator,
                "submitted_by": operator if submitted else None,
                "submitted_at": next_day if submitted else None,
                "approved_by": user_id[f"admin-{r.pbs_key}"] if approved else None,
                "approved_at": next_day + timedelta(hours=2) if approved else None,
            }
        )
        total += 1
        if len(batch) >= CHUNK:
            execute(_ENTRY_SQL, batch)
            batch = []
    if batch:
        execute(_ENTRY_SQL, batch)
    return total


# Fixed literals only (never user input): table and column names cannot be bound parameters.
_GEO = {
    "PBS": ("pbs", "office_point", "service_area"),
    "GRID": ("grids", "site_point", "site_boundary"),
}


def _insert_geography(
    execute: Execute,
    plan: demo.Plan,
    pbs_id: dict[str, int],
    grid_id: dict[str, int],
) -> None:
    for g in plan.geography:
        table, point_col, area_col = _GEO[g.kind]
        row_id = (pbs_id if g.kind == "PBS" else grid_id)[g.key]
        execute(
            f"UPDATE {table} SET {point_col} = "  # noqa: S608
            "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) WHERE id = :id",
            {"lon": g.lon, "lat": g.lat, "id": row_id},
        )
        if g.polygon_wkt:
            execute(
                f"UPDATE {table} SET {area_col} = "  # noqa: S608
                "ST_Multi(ST_SetSRID(ST_GeomFromText(:wkt), 4326)) WHERE id = :id",
                {"wkt": g.polygon_wkt, "id": row_id},
            )


# ---------------------------------------------------------------------------- command line


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="python -m scripts.seed_demo",
        description="Seed SYNTHETIC demo data (development only).",
    )
    ap.add_argument("--days", type=int, default=70)
    ap.add_argument("--seed", type=int, default=20260101)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--with-demo-geography", action="store_true")
    ap.add_argument("--approve-demo-target", action="store_true")
    ap.add_argument(
        "--today",
        type=date.fromisoformat,
        default=None,
        help="override the business date (YYYY-MM-DD)",
    )
    return ap.parse_args(argv)


def _print_summary(plan: demo.Plan, entries: int) -> None:
    c = demo.summarize(plan)
    print(
        f"Synthetic demo data: {c['zones']} zones, {c['pbs']} PBS, {c['grids']} grids, "
        f"{c['feeders']} feeders, {c['assignments']} assignments, {c['users']} users, "
        f"{entries} hourly entries over {c['days']} days "
        f"({plan.start} to {plan.today - timedelta(days=1)})."
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse(argv)
    try:
        if args.today is None:
            tzname = os.environ.get("BUSINESS_TIMEZONE", "Asia/Dhaka")
            plan_today = datetime.now(ZoneInfo(tzname)).date()
        else:
            plan_today = args.today
        plan = demo.build_plan(plan_today, args.days)
    except ValueError as exc:
        print(f"seed_demo: {exc}", file=sys.stderr)
        return 2
    options = SeedOptions(
        with_geography=args.with_demo_geography,
        approve_target=args.approve_demo_target,
        seed=args.seed,
    )

    if args.dry_run:
        _print_summary(plan, sum(1 for _ in demo.iter_entries(plan, options.seed)))
        print("Dry run: nothing was written.")
        return 0

    # Real run: database-related imports happen only here, so --dry-run and the unit tests
    # need none of them.
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from app.config import get_settings
    from app.core.context import RequestContext
    from app.core.security import hash_password
    from app.database import get_engine
    from app.features.audit import service as audit

    settings = get_settings()
    problems = demo.check_environment(os.environ, settings.database_url)
    if problems:
        print("seed_demo refuses to run:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 2
    now = datetime.now(ZoneInfo(settings.business_timezone))
    if args.today is None:
        plan = demo.build_plan(now.date(), args.days)

    with Session(get_engine()) as db:

        def execute(sql: str, params: Any) -> list[tuple[Any, ...]]:
            res = db.execute(text(sql), params if params is not None else {})
            return [tuple(row) for row in res.fetchall()] if res.returns_rows else []

        def write_audit(actor_id: int, details: dict[str, Any]) -> None:
            audit.record(
                db,
                RequestContext(user_agent="cli:seed_demo"),
                actor_user_id=actor_id,
                action="demo.seed",
                entity_type="seed",
                entity_id="demo",
                new=details,
            )

        try:
            result = seed_database(
                execute,
                plan,
                options,
                hash_password=hash_password,
                now=now,
                write_audit=write_audit,
            )
        except SeedRefused as exc:
            db.rollback()
            print(f"seed_demo: {exc}", file=sys.stderr)
            return 1
        except Exception:
            db.rollback()
            raise
        db.commit()

    _print_summary(plan, result.counts["entries"])
    print("\nSign-in accounts (passwords are shown ONCE and stored only as hashes):")
    for email, role, password in result.credentials:
        print(f"  {email:<34} {role:<14} {password}")
    if options.approve_target:
        state = "APPROVED (demo only)"
    else:
        state = "a DRAFT (approve it on the Targets screen to try training)"
    print(
        f"\nDemo target definition '{TARGET_NAME}' v1 is {state}; "
        "it is synthetic, not a business decision."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
