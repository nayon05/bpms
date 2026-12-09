from datetime import UTC, datetime

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Conflict, Forbidden, Invalid, NotFound
from app.core.permissions import Principal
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


def _actor(db: Session, p: Principal) -> rules.Actor:
    """D-05: a non-super actor carries the delegation version in force NOW (changes apply immediately)."""
    delegation = rules.ALL_DELEGATION if rules.SUPER_ADMIN in p.roles else delegation_repo.in_force(db).grants
    return rules.Actor(p.user_id, frozenset(p.roles), p.pbs_id, delegation)


def _raise(problem: rules.Problem) -> None:
    kind, message = problem
    if kind == "forbidden":
        raise Forbidden(message)
    if kind == "conflict":
        raise Conflict(message)
    raise Invalid(message)


def _out(user: User, roles: list[str]) -> UserOut:
    locked_until = user.locked_until if user.locked_until and user.locked_until > datetime.now(UTC) else None
    return UserOut(
        id=user.id, email=user.email, full_name=user.full_name, pbs_id=user.pbs_id,
        roles=roles, is_active=user.is_active, created_at=user.created_at,
        must_change_password=user.must_change_password, locked_until=locked_until,
    )


def _snapshot(user: User, roles: list[str]) -> dict[str, object]:
    return {**audit.snapshot(user, exclude=_AUDIT_EXCLUDE), "roles": roles}


def _target(user: User, roles: list[str]) -> rules.Target:
    return rules.Target(user.id, frozenset(roles), user.pbs_id, user.is_active)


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


def create_user(
    db: Session, ctx: RequestContext, p: Principal, body: UserCreate,
) -> tuple[UserOut, str]:
    actor = _actor(db, p)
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
        must_change_password=True,   # the administrator knows this password: the person must replace it
    )
    with translate_db_errors():
        db.add(user)
        db.flush()
    repo.set_single_role(db, user.id, body.role)
    audit.record(
        db, ctx, actor_user_id=p.user_id, action="user.create", entity_type="user",
        entity_id=user.id, new=_snapshot(user, [body.role]),
    )
    db.commit()
    return _out(user, [body.role]), password


def update_user(
    db: Session, ctx: RequestContext, p: Principal, user_id: int, body: UserUpdate,
) -> UserOut:
    user = repo.get_scoped(db, p.scope, user_id, for_update=True)
    if user is None:
        raise NotFound("User not found")
    changes = body.model_dump(exclude_unset=True)
    for field in ("full_name", "is_active", "role"):
        if field in changes and changes[field] is None:
            raise Invalid(f"{field} cannot be null")
    old_roles = repo.roles_by_user(db, [user.id])[user.id]
    old = _snapshot(user, old_roles)
    # Lock the active super admins (stable order) so the "last super admin" check cannot race.
    other_supers = len(repo.lock_active_super_admin_ids(db) - {user.id})
    problem = rules.update_problem(
        _actor(db, p), _target(user, old_roles),
        new_role=changes.get("role"), new_pbs_id=changes.get("pbs_id"),
        pbs_given="pbs_id" in changes, new_is_active=changes.get("is_active"),
        other_active_super_admins=other_supers,
        name_changes="full_name" in changes and changes["full_name"].strip() != user.full_name,
    )
    if problem:
        _raise(problem)
    access_before = report_access_repo.count_unrevoked(db, user.id)   # BEFORE any change (a query autoflushes pending changes)
    new_pbs = changes["pbs_id"] if "pbs_id" in changes else user.pbs_id
    if new_pbs is not None and new_pbs != user.pbs_id and db.get(Pbs, new_pbs) is None:
        raise NotFound("PBS not found")
    if "full_name" in changes:
        user.full_name = changes["full_name"].strip()
    user.pbs_id = new_pbs
    if "is_active" in changes:
        user.is_active = changes["is_active"]
    new_roles = old_roles
    if changes.get("role") is not None and {changes["role"]} != set(old_roles):
        new_roles = [changes["role"]]
        repo.set_single_role(db, user.id, changes["role"])
    with translate_db_errors():
        db.flush()                                          # the 0031 triggers revoke D-04 grants on a role/PBS/active change
    revoked_access = access_before - report_access_repo.count_unrevoked(db, user.id)
    if "is_active" in changes and not user.is_active:
        repo.revoke_all_refresh_tokens(db, user.id)        # deactivation must end every session
    action = "user.update"
    if "is_active" in changes and changes["is_active"] != old["is_active"]:
        action = "user.activate" if user.is_active else "user.deactivate"
    audit.record(
        db, ctx, actor_user_id=p.user_id, action=action, entity_type="user",
        entity_id=user.id, old=old,
        new={**_snapshot(user, new_roles), **({"report_access_revoked": revoked_access} if revoked_access else {})},
    )
    db.commit()
    return _out(user, new_roles)


def reset_password(db: Session, ctx: RequestContext, p: Principal, user_id: int) -> str:
    user = repo.get_scoped(db, p.scope, user_id, for_update=True)
    if user is None:
        raise NotFound("User not found")
    roles = repo.roles_by_user(db, [user.id])[user.id]
    problem = rules.reset_problem(_actor(db, p), _target(user, roles))
    if problem:
        _raise(problem)
    password = rules.generate_temporary_password(user.email)
    user.password_hash = hash_password(password)
    user.must_change_password = True
    user.failed_login_count, user.last_failed_login_at, user.locked_until = 0, None, None
    repo.revoke_all_refresh_tokens(db, user.id)
    audit.record(                                  # never the password, nor its hash
        db, ctx, actor_user_id=p.user_id, action="user.reset_password", entity_type="user",
        entity_id=user.id, new={"sessions_revoked": True, "must_change_password": True, "lockout_cleared": True},
    )
    db.commit()
    return password


def unlock_user(db: Session, ctx: RequestContext, p: Principal, user_id: int) -> UserOut:
    """Clear a lockout without touching the password (the person may simply have mistyped it too often)."""
    user = repo.get_scoped(db, p.scope, user_id, for_update=True)
    if user is None:
        raise NotFound("User not found")
    roles = repo.roles_by_user(db, [user.id])[user.id]
    problem = rules.manage_problem(_actor(db, p), _target(user, roles), rules.UNLOCK)
    if problem:
        _raise(problem)
    was_locked_until = user.locked_until.isoformat() if user.locked_until else None
    user.failed_login_count, user.last_failed_login_at, user.locked_until = 0, None, None
    audit.record(db, ctx, actor_user_id=p.user_id, action="user.unlock", entity_type="user",
                 entity_id=user.id, new={"previous_locked_until": was_locked_until})
    db.commit()
    return _out(user, roles)
