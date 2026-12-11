"""Prepare the official demand target and bring the DEMO target onto it (DEM-1 follow-up). Never approves anything.

Usage (from backend/; dry run unless --apply):
  uv run python -m scripts.ml_targets official (--actor-email EMAIL | --as-creator-of TARGET_ID) [--apply]
  uv run python -m scripts.ml_targets demo     (--actor-email EMAIL | --as-creator-of TARGET_ID) [--apply]

official  creates OFFICIAL-demand as a DRAFT: DERIVED, LINEAR local_generation_mw + received_from_grid_mw + loadshed_mw + loss_mw,
          feeder aggregation SUM (AGG-1), eligible statuses = the central policy in force. Nothing happens when a DRAFT or APPROVED
          definition of that name already exists. Approval stays a SUPER_ADMIN action in the app (hour convention + sign-off note).
demo      edits the latest DEMO-synthetic-demand definition to the same formula, when it is a DRAFT that still reads demand_mw.
          An APPROVED or RETIRED one is never edited (definitions are immutable once approved): the script says so and stops.

Both go through the normal services (the same validation and audit rows as the API, user agent cli:ml_targets). The acting user must
be active and hold forecast:target_manage. No measurement is read or written.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

import app.models  # noqa: F401 - registers every mapper
from app.core.context import RequestContext
from app.core.exceptions import AppError
from app.core.permissions import Perm, Principal
from app.database import get_engine
from app.features.forecasting import service
from app.features.forecasting.models import TargetDefinition as T
from app.features.forecasting.schemas import TargetCreate, TargetUpdate
from app.features.users import repository as users
from app.ml.target import (
    OFFICIAL_DEMAND_SEMANTICS,
    OFFICIAL_DEMAND_SPEC,
    TargetStatus,
    required_columns,
)

OFFICIAL_NAME = "OFFICIAL-demand"
OFFICIAL_DESCRIPTION = (
    "Official demand (CLAUDE.md section 6, approved 2026-11-25): Local Generation + Received from Grid + Load Shed "
    "+ Loss, per PBS hour, feeders summed (AGG-1). Reads only the four components, never demand_mw (DEM-1)."
)
DEMO_NAME = "DEMO-synthetic-demand"
DEMO_DESCRIPTION = (
    "DEMO ONLY: the official demand formula (local generation + received from grid + load shed + loss) over SYNTHETIC "
    "data, for exercising the pipeline. This is NOT a business-approved definition or data set."
)
CTX = RequestContext(user_agent="cli:ml_targets")


def _actor(db: Session, email: str | None, creator_of: int | None) -> Principal:
    if creator_of is not None:
        target = db.get(T, creator_of)
        if target is None:
            raise SystemExit(f"target definition {creator_of} not found")
        user_id = target.created_by
    else:
        user = users.get_by_email(db, email or "")
        if user is None:
            raise SystemExit("no user with that email")
        user_id = user.id
    p = users.load_principal(db, user_id)
    if p is None:
        raise SystemExit(f"user {user_id} is unknown or inactive")
    if not p.has(Perm.FORECAST_TARGET_MANAGE):
        raise SystemExit(f"user {user_id} lacks {Perm.FORECAST_TARGET_MANAGE.value}")
    return p


def _latest(db: Session, name: str) -> T | None:
    return db.scalars(select(T).where(T.name == name).order_by(T.version.desc())).first()


def official(db: Session, p: Principal, apply: bool) -> str:
    existing = db.scalars(
        select(T).where(
            T.name == OFFICIAL_NAME,
            T.status.in_((TargetStatus.DRAFT.value, TargetStatus.APPROVED.value)),
        )
    ).first()
    if existing is not None:
        return f"unchanged: {OFFICIAL_NAME} v{existing.version} (id {existing.id}) already exists as {existing.status}"
    body = TargetCreate(
        name=OFFICIAL_NAME,
        description=OFFICIAL_DESCRIPTION,
        source_semantics=OFFICIAL_DEMAND_SEMANTICS,
        spec=OFFICIAL_DEMAND_SPEC,
        feeder_aggregation="SUM",
    )
    if not apply:
        return f"would create {OFFICIAL_NAME} as a DRAFT acting as user {p.user_id} (dry run; add --apply)"
    obj = service.create_target(db, CTX, p, body)
    return f"created {OFFICIAL_NAME} v{obj.version} (id {obj.id}) as DRAFT; approval is a SUPER_ADMIN action in the app"


def demo(db: Session, p: Principal, apply: bool) -> str:
    target = _latest(db, DEMO_NAME)
    if target is None:
        return f"unchanged: no {DEMO_NAME} definition"
    if target.spec == OFFICIAL_DEMAND_SPEC and target.source_semantics == OFFICIAL_DEMAND_SEMANTICS:
        return f"unchanged: {DEMO_NAME} (id {target.id}) already uses the official formula"
    if "demand_mw" not in required_columns(target.spec):
        return f"unchanged: {DEMO_NAME} (id {target.id}) does not read demand_mw; not touched"
    if target.status != TargetStatus.DRAFT.value:
        return (
            f"refused: {DEMO_NAME} (id {target.id}) is {target.status}; an approved definition is immutable and can no longer "
            "be trained (DEM-1). Create a new version with the official formula instead"
        )
    if not apply:
        return f"would edit {DEMO_NAME} (id {target.id}) to the official formula acting as user {p.user_id} (dry run; add --apply)"
    service.update_target(
        db,
        CTX,
        p,
        target.id,
        TargetUpdate(
            source_semantics=OFFICIAL_DEMAND_SEMANTICS,
            spec=OFFICIAL_DEMAND_SPEC,
            description=DEMO_DESCRIPTION,
        ),
    )
    return f"edited {DEMO_NAME} (id {target.id}) to the official formula; still DRAFT"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m scripts.ml_targets", description=__doc__.splitlines()[0]
    )
    ap.add_argument("command", choices=("official", "demo"))
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--actor-email")
    who.add_argument("--as-creator-of", type=int, metavar="TARGET_ID")
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    args = ap.parse_args(argv)
    with Session(get_engine()) as db:
        p = _actor(db, args.actor_email, args.as_creator_of)
        try:
            print((official if args.command == "official" else demo)(db, p, args.apply))
        except AppError as exc:
            print(f"refused: {exc.message}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
