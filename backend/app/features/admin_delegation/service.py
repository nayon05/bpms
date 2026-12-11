"""D-05: the delegation matrix. Reading the CURRENT matrix needs users:manage (a PBS admin's screen must know what to offer);
the history and every change need admin_delegation:manage AND the SUPER_ADMIN role. Changes apply immediately and are audited."""

from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Conflict, Invalid
from app.core.permissions import Perm, Principal
from app.features.admin_delegation import repository as repo
from app.features.admin_delegation.models import AdminDelegationVersion as V
from app.features.admin_delegation.schemas import (
    DelegationChange,
    DelegationCurrent,
    DelegationOverview,
    DelegationVersionOut,
    Grant,
)
from app.features.audit import service as audit
from app.features.users import rules
from app.shared.db import translate_db_errors


class NothingToChange(Conflict):
    code = "nothing_to_change"


class DuplicateGrant(Invalid):
    code = "grants_duplicate"


def require_manage(p: Principal) -> None:
    p.require(Perm.ADMIN_DELEGATION_MANAGE)
    p.require_super_admin()  # THE super admin test (Principal.is_super_admin), never the data scope


def _ordered(grants: frozenset[tuple[str, str]]) -> list[Grant]:
    return [
        Grant(role=r, action=a)
        for r in rules.DELEGABLE_ROLES
        for a in rules.DELEGATION_ACTIONS
        if (r, a) in grants
    ]


def _out(v: V, current_no: int) -> DelegationVersionOut:
    return DelegationVersionOut(
        id=v.id,
        version_no=v.version_no,
        grants=_ordered(repo.pairs(v.grants)),
        effective_from=v.effective_from,
        reason=v.reason,
        created_by=v.created_by,
        current=v.version_no == current_no,
    )


def current(db: Session, p: Principal) -> DelegationCurrent:
    p.require(Perm.USERS_MANAGE)
    now = repo.in_force(db)
    return DelegationCurrent(
        version_no=now.version_no,
        roles=list(rules.DELEGABLE_ROLES),
        actions=list(rules.DELEGATION_ACTIONS),
        grants=_ordered(now.grants),
    )


def overview(db: Session, p: Principal) -> DelegationOverview:
    require_manage(p)
    rows = repo.versions(db)
    outs = [_out(v, rows[0].version_no) for v in rows]
    return DelegationOverview(
        roles=list(rules.DELEGABLE_ROLES),
        actions=list(rules.DELEGATION_ACTIONS),
        current=outs[0],
        versions=outs,
    )


def change(
    db: Session, ctx: RequestContext, p: Principal, body: DelegationChange
) -> DelegationVersionOut:
    require_manage(p)
    repo.lock_changes(db)  # concurrent changes queue; each sees the previous one
    new = frozenset((g.role, g.action) for g in body.grants)
    if len(new) != len(body.grants):
        raise DuplicateGrant("Each role and action may be listed only once")
    last = repo.latest(db)
    old = repo.pairs(last.grants)
    if new == old:
        raise NothingToChange("This is already the delegation in force")
    obj = V(
        version_no=last.version_no + 1,
        grants=[f"{r}:{a}" for r, a in sorted(new)],
        reason=body.reason.strip(),
        created_by=p.user_id,
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()  # the trigger stamps effective_from; CHECK and trigger are the backstop
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="admin_delegation.change",
        entity_type="admin_delegation_version",
        entity_id=obj.id,
        old={"version_no": last.version_no, "grants": sorted(f"{r}:{a}" for r, a in old)},
        new={
            "version_no": obj.version_no,
            "grants": sorted(obj.grants),
            "reason": obj.reason,
            "added": sorted(f"{r}:{a}" for r, a in new - old),
            "removed": sorted(f"{r}:{a}" for r, a in old - new),
        },
    )
    db.commit()
    return _out(obj, obj.version_no)
