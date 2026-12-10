"""User administration. Pure decisions live in `rules`; this module adds the database facts and the transaction.

R2 (owner approval, 2026-12-10): REB accounts are administered here too. The server assigns BREB to every REB account (no client
ever sends an organization); a REB_ADMIN manages PBS_ADMIN, PBS_OPERATOR, PBS_REPORT_VIEWER, REB_OPERATOR and REB_REPORT_VIEWER
accounts and never a SUPER_ADMIN, a REB_ADMIN or itself, and never changes a role. A super admin and a PBS admin (D-05) keep their
role changes (owner decisions, 2026-12-10); no role change moves an account between BREB and a PBS.

Every write is ONE transaction, in this order: lock the actor (FOR SHARE) and re-read it (refused if it is no longer the account
that was authenticated), lock the target (FOR UPDATE, within the caller's scope: 404 otherwise), decide with the pure rules,
apply, check this account's affiliation (0039), revoke sessions where required, audit, commit.
"""
from datetime import UTC, datetime

from sqlalchemy import func, or_, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Conflict, Forbidden, Invalid, NotFound
from app.core.permissions import Perm, Principal, effective_permissions
from app.core.security import hash_password
from app.features.admin_delegation import repository as delegation_repo
from app.features.audit import service as audit
from app.features.pbs.models import Pbs
from app.features.report_access import repository as report_access_repo
from app.features.users import repository as repo
from app.features.users import rules
from app.features.users.models import User
from app.features.users.schemas import UserCreate, UserOut, UserUpdate
from app.shared.db import translate_db_errors
from app.shared.like import ESCAPE, contains_pattern
from app.shared.pagination import PageParams, paginate

_AUDIT_EXCLUDE = frozenset({"password_hash", "failed_login_count", "last_failed_login_at"})


# ---- coded errors (the error envelope's `code`) ----------------------------------------------------------------------------
class RoleNotManageable(Forbidden):
    code = rules.ROLE_NOT_MANAGEABLE


class AffiliationInvalid(Invalid):
    code = rules.AFFILIATION_INVALID


class RoleChangeNotAllowed(Invalid):
    code = rules.ROLE_CHANGE_NOT_ALLOWED


_CODED: dict[str, type[Forbidden] | type[Invalid]] = {
    rules.ROLE_NOT_MANAGEABLE: RoleNotManageable,
    rules.AFFILIATION_INVALID: AffiliationInvalid,
    rules.ROLE_CHANGE_NOT_ALLOWED: RoleChangeNotAllowed,
}


class RoleChangeForbidden(Forbidden):
    code = rules.ROLE_CHANGE_NOT_ALLOWED


def _raise(problem: rules.Problem) -> None:
    kind, message = problem[0], problem[1]
    if len(problem) == 3:
        if kind == "forbidden" and problem[2] == rules.ROLE_CHANGE_NOT_ALLOWED:
            raise RoleChangeForbidden(message)                  # a REB admin's refused role change: 403, same code
        raise _CODED[problem[2]](message)
    if kind == "forbidden":
        raise Forbidden(message)
    if kind == "conflict":
        raise Conflict(message)
    raise Invalid(message)


# ---- the actor, re-read under a lock ---------------------------------------------------------------------------------------
def _actor(db: Session, p: Principal) -> rules.Actor:
    """D-05: a PBS admin carries the delegation version in force NOW (changes apply immediately)."""
    delegation = rules.ALL_DELEGATION if rules.SUPER_ADMIN in p.roles else delegation_repo.in_force(db).grants
    return rules.Actor(p.user_id, frozenset(p.roles), p.pbs_id, delegation)


def _revalidated_actor(db: Session, p: Principal) -> rules.Actor:
    """Called AFTER `repo.lock_for_management` holds the actor's row FOR SHARE: the actor must still be the account that was
    authenticated (active, same role, PBS and organization) and still hold users:manage. A demotion or deactivation committed
    after authentication therefore refuses the request; one attempted at the same time waits for this transaction."""
    user = db.get(User, p.user_id, populate_existing=True)
    roles, perms = repo.roles_and_permissions(db, p.user_id)
    if (user is None or not user.is_active or roles != frozenset(p.roles) or user.pbs_id != p.pbs_id
            or user.organization_id != p.organization_id
            or Perm.USERS_MANAGE.value not in effective_permissions(roles, perms)):
        raise Forbidden("Your account changed while this request was in progress; sign in again")
    return _actor(db, p)


def _check_affiliation(db: Session, user_id: int) -> None:
    """Run the 0039 role/organization/PBS check for THIS account now (`bpms_check_user_affiliation`, the function the commit-time
    triggers call), so a violation is a 422 with a generic message (the function's own text names account ids) instead of a failed
    COMMIT. Only the changed account is checked; the deferred triggers still check everything at COMMIT."""
    db.flush()
    try:
        with db.begin_nested():
            db.execute(text("SELECT bpms_check_user_affiliation(:uid)"), {"uid": user_id})
    except DBAPIError as exc:
        raise AffiliationInvalid("The account's role, organization and PBS do not match") from exc


def _out(user: User, roles: list[str]) -> UserOut:
    locked_until = user.locked_until if user.locked_until and user.locked_until > datetime.now(UTC) else None
    return UserOut(
        id=user.id, email=user.email, full_name=user.full_name, pbs_id=user.pbs_id, organization_id=user.organization_id,
        roles=roles, is_active=user.is_active, created_at=user.created_at,
        must_change_password=user.must_change_password, locked_until=locked_until,
    )


def _snapshot(user: User, roles: list[str]) -> dict[str, object]:
    return {**audit.snapshot(user, exclude=_AUDIT_EXCLUDE), "roles": roles}   # includes organization_id


def _target(user: User, roles: list[str]) -> rules.Target:
    return rules.Target(user.id, frozenset(roles), user.pbs_id, user.is_active)


def _locked_target(db: Session, p: Principal, user_id: int, *, super_admins: bool = False) -> tuple[User, rules.Actor]:
    """Lock actor and target (ascending id order), re-validate the actor, then read the target inside the caller's scope."""
    repo.lock_for_management(db, p.user_id, user_id, super_admins=super_admins)
    actor = _revalidated_actor(db, p)
    user = repo.get_scoped(db, p.scope, user_id, for_update=True)
    if user is None:
        raise NotFound("User not found")
    return user, actor


# ---- reads -----------------------------------------------------------------------------------------------------------------
def list_users(
    db: Session, p: Principal, params: PageParams, *, q: str | None, role: str | None,
    pbs_id: int | None, is_active: bool | None,
) -> tuple[list[UserOut], int]:
    stmt = repo.scoped(p.scope)
    scoped_pbs = p.scope.restrict_pbs_id(pbs_id)      # 404 for another PBS; own PBS otherwise
    if scoped_pbs is not None:
        stmt = stmt.where(User.pbs_id == scoped_pbs)
    if q and q.strip():
        like = contains_pattern(q)
        stmt = stmt.where(or_(
            func.lower(User.email).like(like, escape=ESCAPE),
            func.lower(User.full_name).like(like, escape=ESCAPE),
        ))
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    if role:
        stmt = repo.with_role(stmt, role)
    rows, total = paginate(db, stmt.order_by(func.lower(User.email)), params)
    users = [r[0] for r in rows]
    roles = repo.roles_by_user(db, [u.id for u in users])
    return [_out(u, roles[u.id]) for u in users], total


def get_user(db: Session, p: Principal, user_id: int) -> UserOut:
    user = repo.get_scoped(db, p.scope, user_id)
    if user is None:
        raise NotFound("User not found")
    return _out(user, repo.roles_by_user(db, [user.id])[user.id])


# ---- writes ----------------------------------------------------------------------------------------------------------------
def create_user(
    db: Session, ctx: RequestContext, p: Principal, body: UserCreate,
) -> tuple[UserOut, str]:
    repo.lock_for_management(db, p.user_id)
    actor = _revalidated_actor(db, p)
    pbs_id, problem = rules.effective_create_pbs(actor, body.pbs_id)
    if problem:
        _raise(problem)
    email = body.email.strip()
    problem = rules.creation_problem(actor, body.role, pbs_id, email, body.full_name)
    if problem:
        _raise(problem)
    if pbs_id is not None and db.get(Pbs, pbs_id) is None:
        raise NotFound("PBS not found")
    password = rules.generate_temporary_password(email)
    user = User(
        email=email, full_name=body.full_name.strip(),
        password_hash=hash_password(password), pbs_id=pbs_id,
        organization_id=rules.organization_for(body.role, repo.breb_id(db)),   # server-assigned, never from the client
        must_change_password=True,   # the administrator knows this password: the person must replace it
    )
    with translate_db_errors():
        db.add(user)
        db.flush()
    repo.set_single_role(db, user.id, body.role)
    _check_affiliation(db, user.id)
    audit.record(
        db, ctx, actor_user_id=p.user_id, action="user.create", entity_type="user",
        entity_id=user.id, new=_snapshot(user, [body.role]),
    )
    db.commit()
    return _out(user, [body.role]), password


def update_user(
    db: Session, ctx: RequestContext, p: Principal, user_id: int, body: UserUpdate,
) -> UserOut:
    changes = body.model_dump(exclude_unset=True)
    for field in ("full_name", "is_active", "role"):
        if field in changes and changes[field] is None:
            raise Invalid(f"{field} cannot be null")
    # Only a change that could remove an active super admin needs every super admin locked (last-super-admin rule).
    could_remove_super = changes.get("is_active") is False or (changes.get("role") not in (None, rules.SUPER_ADMIN))
    user, actor = _locked_target(db, p, user_id, super_admins=could_remove_super)
    old_roles = repo.roles_by_user(db, [user.id])[user.id]
    old = _snapshot(user, old_roles)
    other_supers = len(repo.active_super_admin_ids(db) - {user.id})
    problem = rules.update_problem(
        actor, _target(user, old_roles),
        new_role=changes.get("role"), new_pbs_id=changes.get("pbs_id"),
        pbs_given="pbs_id" in changes, new_is_active=changes.get("is_active"),
        other_active_super_admins=other_supers,
        name_changes="full_name" in changes and changes["full_name"].strip() != user.full_name,
    )
    if problem:
        _raise(problem)
    access_before = report_access_repo.count_unrevoked(db, user.id)   # BEFORE any change (a query autoflushes pending changes)
    new_pbs = changes["pbs_id"] if "pbs_id" in changes else user.pbs_id
    pbs_moved = new_pbs != user.pbs_id
    if pbs_moved and new_pbs is not None and db.get(Pbs, new_pbs) is None:
        raise NotFound("PBS not found")
    if "full_name" in changes:
        user.full_name = changes["full_name"].strip()
    user.pbs_id = new_pbs                                   # the organization never changes: no role change crosses BREB/PBS
    if "is_active" in changes:
        user.is_active = changes["is_active"]
    new_roles = old_roles
    if changes.get("role") is not None and {changes["role"]} != set(old_roles):
        new_roles = [changes["role"]]
        repo.set_single_role(db, user.id, changes["role"])
    with translate_db_errors():
        db.flush()                                          # the grant triggers revoke D-04 grants on a role/PBS/active change
    _check_affiliation(db, user.id)
    revoked_access = access_before - report_access_repo.count_unrevoked(db, user.id)
    if ("is_active" in changes and not user.is_active) or pbs_moved:
        repo.revoke_all_refresh_tokens(db, user.id)        # deactivation or a PBS move ends every session
    action = "user.update"
    if "is_active" in changes and changes["is_active"] != old["is_active"]:
        action = "user.activate" if user.is_active else "user.deactivate"
    audit.record(
        db, ctx, actor_user_id=p.user_id, action=action, entity_type="user",
        entity_id=user.id, old=old,
        new={**_snapshot(user, new_roles), **({"report_access_revoked": revoked_access} if revoked_access else {}),
             **({"sessions_revoked": True} if pbs_moved else {})},
    )
    db.commit()
    return _out(user, new_roles)


def reset_password(db: Session, ctx: RequestContext, p: Principal, user_id: int) -> str:
    user, actor = _locked_target(db, p, user_id)
    roles = repo.roles_by_user(db, [user.id])[user.id]
    problem = rules.reset_problem(actor, _target(user, roles))
    if problem:
        _raise(problem)
    password = rules.generate_temporary_password(user.email)
    user.password_hash = hash_password(password)
    user.must_change_password = True
    user.failed_login_count, user.last_failed_login_at, user.locked_until = 0, None, None
    repo.revoke_all_refresh_tokens(db, user.id)
    audit.record(                                  # never the password, nor its hash
        db, ctx, actor_user_id=p.user_id, action="user.reset_password", entity_type="user",
        entity_id=user.id, new={"sessions_revoked": True, "must_change_password": True, "lockout_cleared": True,
                                "organization_id": user.organization_id, "pbs_id": user.pbs_id},
    )
    db.commit()
    return password


def unlock_user(db: Session, ctx: RequestContext, p: Principal, user_id: int) -> UserOut:
    """Clear a lockout without touching the password (the person may simply have mistyped it too often)."""
    user, actor = _locked_target(db, p, user_id)
    roles = repo.roles_by_user(db, [user.id])[user.id]
    problem = rules.unlock_problem(actor, _target(user, roles))
    if problem:
        _raise(problem)
    was_locked_until = user.locked_until.isoformat() if user.locked_until else None
    user.failed_login_count, user.last_failed_login_at, user.locked_until = 0, None, None
    audit.record(db, ctx, actor_user_id=p.user_id, action="user.unlock", entity_type="user",
                 entity_id=user.id, new={"previous_locked_until": was_locked_until,
                                         "organization_id": user.organization_id, "pbs_id": user.pbs_id})
    db.commit()
    return _out(user, roles)
