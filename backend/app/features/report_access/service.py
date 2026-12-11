"""D-04 (amended by 0039): grant and revoke PBS for REB report viewers. Every function needs report_access:manage AND the role SUPER_ADMIN or REB_ADMIN.
The grants themselves take effect on the viewer's NEXT request (the principal is rebuilt from the database every time)."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.pbs.models import Pbs
from app.features.report_access import repository as repo
from app.features.report_access.models import ReportViewerPbsGrant as G
from app.features.report_access.rules import (
    CodedConflict,
    CodedInvalid,
    Grantee,
    grant_problem,
    require_manage,
    state,
)
from app.features.report_access.schemas import GrantCreate, GrantOut
from app.features.users import repository as users_repo
from app.features.users.models import User
from app.shared.db import translate_db_errors
from app.shared.pagination import PageParams, paginate


def _out(db: Session, g: G, today: date) -> GrantOut:
    email = db.scalar(select(User.email).where(User.id == g.user_id))
    pbs = db.get(Pbs, g.pbs_id)
    return GrantOut(
        id=g.id,
        user_id=g.user_id,
        user_email=email or "",
        pbs_id=g.pbs_id,
        pbs_code=pbs.code if pbs else "",
        pbs_name=pbs.name if pbs else "",
        valid_to=g.valid_to,
        reason=g.reason,
        granted_by=g.granted_by,
        granted_at=g.granted_at,
        revoked_at=g.revoked_at,
        revoked_by=g.revoked_by,
        revoke_reason=g.revoke_reason,
        state=state(g.revoked_at is not None, g.valid_to, today),
    )


def _snapshot(g: G) -> dict[str, object]:
    return {
        "user_id": g.user_id,
        "pbs_id": g.pbs_id,
        "valid_to": g.valid_to.isoformat() if g.valid_to else None,
        "reason": g.reason,
        "revoked": g.revoked_at is not None,
        "revoke_reason": g.revoke_reason,
    }


def list_grants(
    db: Session,
    p: Principal,
    params: PageParams,
    *,
    user_id: int | None,
    pbs_id: int | None,
    include_ended: bool,
) -> tuple[list[GrantOut], int]:
    require_manage(p)
    pbs_id = p.scope.restrict_pbs_id(
        pbs_id
    )  # the caller's scope decides (ALL for every manager); never the client
    today = repo.today(db)
    rows, total = paginate(db, repo.listing(user_id, pbs_id, include_ended), params)
    return [_out(db, r[0], today) for r in rows], total


def grant(db: Session, ctx: RequestContext, p: Principal, body: GrantCreate) -> GrantOut:
    require_manage(p)
    user = db.get(
        User, body.user_id, with_for_update=True
    )  # serialises with role / PBS / active changes of the same account
    if user is None:
        raise NotFound("User not found")
    if db.get(Pbs, body.pbs_id) is None or not p.scope.can_access_pbs(body.pbs_id):
        raise NotFound("PBS not found")
    roles, perms = users_repo.roles_and_permissions(db, user.id)
    today = repo.today(db)
    problem = grant_problem(
        Grantee(roles, perms, user.is_active, user.pbs_id, user.organization_id),
        body.pbs_id,
        body.valid_to,
        today,
    )
    if problem:
        raise CodedInvalid(*problem)
    existing = repo.unrevoked(db, user.id, body.pbs_id)
    superseded = None
    if existing is not None:
        if state(False, existing.valid_to, today) == "ACTIVE":
            raise CodedConflict(
                "already_granted",
                "This viewer already has this PBS; revoke it first to change its end date",
            )
        superseded = _snapshot(
            existing
        )  # past its end date: close it so the new grant becomes the single open one
        existing.revoked_at, existing.revoked_by = repo.now(db), p.user_id
        existing.revoke_reason = "superseded by a new grant"
    obj = G(
        user_id=user.id,
        pbs_id=body.pbs_id,
        valid_to=body.valid_to,
        reason=body.reason.strip(),
        granted_by=p.user_id,
    )
    with translate_db_errors():
        db.flush()  # the superseded grant is closed before the new one is inserted (unique index)
        db.add(obj)
        db.flush()  # trigger and unique index are the backstop
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="report_access.grant",
        entity_type="report_viewer_pbs_grant",
        entity_id=obj.id,
        old=superseded,
        new=_snapshot(obj),
    )
    db.commit()
    return _out(db, obj, today)


def revoke(db: Session, ctx: RequestContext, p: Principal, grant_id: int, reason: str) -> GrantOut:
    require_manage(p)
    obj = repo.get(db, grant_id, for_update=True)
    if obj is None:
        raise NotFound("Grant not found")
    if obj.revoked_at is not None:
        raise CodedConflict("already_revoked", "This grant is already revoked")
    old = _snapshot(obj)
    obj.revoked_at = repo.now(db)
    obj.revoked_by, obj.revoke_reason = p.user_id, reason.strip()
    with translate_db_errors():
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="report_access.revoke",
        entity_type="report_viewer_pbs_grant",
        entity_id=obj.id,
        old=old,
        new=_snapshot(obj),
    )
    db.commit()
    return _out(db, obj, repo.today(db))
