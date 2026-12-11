from collections.abc import Iterable
from typing import Any

from sqlalchemy import Select, delete, false, func, insert, select, update
from sqlalchemy.orm import Session

from app.core.permissions import (
    Principal,
    RoleName,
    Scope,
    ScopeKind,
    effective_permissions,
    granted_scope_allowed,
    resolve_scope,
)
from app.features.auth.models import RefreshToken
from app.features.organizations.models import BREB_CODE, Organization
from app.features.report_access import repository as report_access_repo
from app.features.users.models import Permission, Role, User, role_permissions, user_roles


def get_by_email(db: Session, email: str) -> User | None:
    return db.scalars(select(User).where(func.lower(User.email) == email.strip().lower())).first()


def get_by_id(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)


def roles_and_permissions(db: Session, user_id: int) -> tuple[frozenset[str], frozenset[str]]:
    """The account's role names and the permission codes they carry (whether or not the account is active)."""
    roles = frozenset(
        db.scalars(
            select(Role.name)
            .join(user_roles, user_roles.c.role_id == Role.id)
            .where(user_roles.c.user_id == user_id)
        )
    )
    perms = frozenset(
        db.scalars(
            select(Permission.code)
            .distinct()
            .join(role_permissions, role_permissions.c.permission_id == Permission.id)
            .join(user_roles, user_roles.c.role_id == role_permissions.c.role_id)
            .where(user_roles.c.user_id == user_id)
        )
    )
    return roles, perms


def load_principal(db: Session, user_id: int) -> Principal | None:
    """Build the effective principal from the DB on EVERY request (nothing is cached, so a role change, deactivation or grant
    revocation applies to the next request). Returns None for unknown or inactive users.

    Reserved permissions are dropped unless the account is a super admin (layer 1 of 3); grants are read only for an account
    that may use them (a read-only REB_REPORT_VIEWER of an organization without a PBS)."""
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        return None
    roles, raw_perms = roles_and_permissions(db, user_id)
    granted = (
        report_access_repo.active_granted_pbs_ids(db, user.id)
        if granted_scope_allowed(roles, raw_perms, user.pbs_id, user.organization_id)
        else frozenset()
    )
    return Principal(
        user.id,
        user.email,
        user.pbs_id,
        roles,
        effective_permissions(roles, raw_perms),
        resolve_scope(roles, user.pbs_id, granted, raw_perms, user.organization_id),
        must_change_password=user.must_change_password,
        organization_id=user.organization_id,
    )


# ---------------------------------------------------------------------------- administration


def scoped(scope: Scope) -> Select[Any]:
    """Users visible to the caller. The PBS filter lives HERE, so a forgotten router check
    cannot leak accounts."""
    scope.ensure_visible()
    stmt = select(User)
    if scope.kind is ScopeKind.PBS:
        stmt = stmt.where(User.pbs_id == scope.pbs_id)
    elif scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(false())  # a GRANTED (read-only) scope administers no accounts
    return stmt


def get_scoped(db: Session, scope: Scope, user_id: int, *, for_update: bool = False) -> User | None:
    stmt = scoped(scope).where(User.id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    return db.scalars(stmt).first()


def roles_by_user(db: Session, user_ids: Iterable[int]) -> dict[int, list[str]]:
    ids = list(user_ids)
    out: dict[int, list[str]] = {i: [] for i in ids}
    if not ids:
        return out
    rows = db.execute(
        select(user_roles.c.user_id, Role.name)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(user_roles.c.user_id.in_(ids))
        .order_by(Role.name)
    )
    for uid, name in rows:
        out[uid].append(name)
    return out


def set_single_role(db: Session, user_id: int, role_name: str) -> None:
    """Replace all of the user's roles with exactly one (the admin API manages one per user)."""
    role_id = db.scalar(select(Role.id).where(Role.name == role_name))
    if role_id is None:
        raise LookupError(f"role {role_name} does not exist")
    db.execute(delete(user_roles).where(user_roles.c.user_id == user_id))
    db.execute(insert(user_roles).values(user_id=user_id, role_id=role_id))


def breb_id(db: Session) -> int:
    """The one organization (0039). Assigned by the server to every REB account; never taken from a client."""
    return db.scalars(select(Organization.id).where(Organization.code == BREB_CODE)).one()


def lock_for_management(
    db: Session, actor_id: int, target_id: int | None = None, *, super_admins: bool = False
) -> None:
    """R2: the row locks of one user-management write, taken in ASCENDING id order so concurrent management requests can never
    deadlock: the actor FOR SHARE (a concurrent demotion or deactivation of the actor waits for, or is seen by, this request),
    the target FOR UPDATE, and every active super admin FOR UPDATE when the change could remove one (last-super-admin rule).
    A row needed in two modes is locked once, in the stronger one."""
    modes: dict[int, bool] = {actor_id: False}  # id -> exclusive?
    if target_id is not None:
        modes[target_id] = True
    if super_admins:
        for sid in db.scalars(
            select(User.id)
            .join(user_roles, user_roles.c.user_id == User.id)
            .join(Role, Role.id == user_roles.c.role_id)
            .where(Role.name == RoleName.SUPER_ADMIN, User.is_active.is_(True))
        ):
            modes[sid] = True
    for uid in sorted(modes):
        db.execute(select(User.id).where(User.id == uid).with_for_update(read=not modes[uid]))


def active_super_admin_ids(db: Session) -> set[int]:
    """Read only: the caller holds their row locks already (`lock_for_management(..., super_admins=True)`)."""
    return set(
        db.scalars(
            select(User.id)
            .join(user_roles, user_roles.c.user_id == User.id)
            .join(Role, Role.id == user_roles.c.role_id)
            .where(Role.name == RoleName.SUPER_ADMIN, User.is_active.is_(True))
        )
    )


def revoke_all_refresh_tokens(db: Session, user_id: int) -> None:
    """Sign the user out everywhere: every unrevoked refresh token is revoked."""
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )


def with_role(stmt: Select[Any], role_name: str) -> Select[Any]:
    holders = (
        select(user_roles.c.user_id)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(Role.name == role_name)
    )
    return stmt.where(User.id.in_(holders))
