import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.context import RequestContext
from app.core.account_lockout import (
    LockoutPolicy,
    LockState,
    after_failure,
    after_success,
    is_locked,
)
from app.core.exceptions import Invalid, Unauthorized
from app.core.security import (
    DUMMY_HASH,
    create_access_token,
    hash_password,
    hash_refresh_token,
    is_current_refresh_token,
    needs_rehash,
    new_refresh_token,
    verify_password,
)
from app.features.audit import service as audit
from app.core.password_policy import password_problems
from app.features.auth.models import RefreshToken
from app.features.auth.schemas import TokenResponse
from app.features.users import repository as users
from app.features.users.models import User

GENERIC_FAILURE = "Invalid credentials"


def lockout_policy(settings: Settings) -> LockoutPolicy:
    return LockoutPolicy(
        settings.lockout_threshold,
        settings.lockout_base_seconds,
        settings.lockout_max_seconds,
        settings.lockout_reset_seconds,
    )


def _lock_state(user: User) -> LockState:
    return LockState(user.failed_login_count, user.last_failed_login_at, user.locked_until)


def _store_lock_state(user: User, state: LockState) -> None:
    user.failed_login_count = state.failures
    user.last_failed_login_at = state.last_failure_at
    user.locked_until = state.locked_until


@dataclass(frozen=True)
class IssuedTokens:
    """What a sign-in or refresh produces. `refresh_token` goes ONLY into the HttpOnly cookie (router), never into JSON."""

    response: TokenResponse
    refresh_token: str

    def __repr__(self) -> str:  # never print the raw token (logs, tracebacks)
        return "IssuedTokens(response=..., refresh_token=<redacted>)"


def _issue(
    db: Session, user_id: int, family_id: uuid.UUID, ctx: RequestContext, settings: Settings
) -> IssuedTokens:
    raw = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user_id,
            token_hash=hash_refresh_token(raw),
            family_id=family_id,
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
            ip_address=ctx.ip,
            user_agent=(ctx.user_agent or "")[:500] or None,
        )
    )
    access, expires_in = create_access_token(user_id, settings)
    return IssuedTokens(TokenResponse(access_token=access, expires_in=expires_in), raw)


def login(
    db: Session, ctx: RequestContext, settings: Settings, email: str, password: str
) -> IssuedTokens:
    user = users.get_by_email(db, email)
    if user is not None:
        # Lock the row and re-read it: concurrent attempts on one account are serialised, so the failure
        # counter cannot be raced past the threshold by parallel requests.
        db.refresh(user, with_for_update=True)
    # Always run one Argon2 verification so unknown users cost about the same as wrong passwords.
    password_ok = verify_password(user.password_hash if user else DUMMY_HASH, password)
    now = datetime.now(UTC)
    state = _lock_state(user) if user else LockState()
    locked = user is not None and is_locked(state, now)
    if user is None or not password_ok or not user.is_active or locked:
        if user is None:
            reason = "unknown_user"
        elif locked:
            reason = "locked"  # the correct password is refused too, with the same public message
        elif not password_ok:
            reason = "bad_password"
        else:
            reason = "inactive"
        if user is not None and user.is_active and not locked and not password_ok:
            new_state = after_failure(state, now, lockout_policy(settings))
            _store_lock_state(user, new_state)
            if is_locked(new_state, now):
                audit.record(
                    db,
                    ctx,
                    actor_user_id=user.id,
                    action="auth.account_locked",
                    entity_type="user",
                    entity_id=user.id,
                    new={
                        "failures": new_state.failures,
                        "locked_until": new_state.locked_until.isoformat()
                        if new_state.locked_until
                        else None,
                    },
                )
        audit.record(
            db,
            ctx,
            actor_user_id=user.id if user else None,
            action="auth.login_failed",
            entity_type="user",
            entity_id=user.id if user else None,
            new={"reason": reason},
        )
        db.commit()
        raise Unauthorized(GENERIC_FAILURE)  # same message for every failure cause
    if state != LockState():
        _store_lock_state(user, after_success())
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    tokens = _issue(db, user.id, uuid.uuid4(), ctx, settings)
    audit.record(
        db, ctx, actor_user_id=user.id, action="auth.login", entity_type="user", entity_id=user.id
    )
    db.commit()
    return tokens


def _revoke_family(db: Session, family_id: uuid.UUID) -> int:
    """Revoke every live token of the family; returns how many were still live."""
    result = cast(
        "CursorResult[Any]",
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        ),
    )
    return int(result.rowcount or 0)


def refresh(
    db: Session, ctx: RequestContext, settings: Settings, raw_token: str | None
) -> IssuedTokens:
    """Rotate: the presented token is revoked and exactly one successor is issued, under a row lock (FOR UPDATE), so
    concurrent refreshes of one token serialise and the later one is treated as reuse (the whole family is revoked)."""
    if raw_token is None or not is_current_refresh_token(raw_token):
        # Missing cookie, garbage, or a pre-B4 token (force re-login): refused before any lookup.
        raise Unauthorized("Invalid refresh token")
    row = db.scalars(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(raw_token))
        .with_for_update()
    ).first()
    if row is None:
        raise Unauthorized("Invalid refresh token")
    if row.revoked_at is not None:
        # A rotated/revoked token was presented again: assume theft, kill the whole family.
        # Audit only when this replay actually killed live tokens: once the family is dead, further
        # replays of its tokens are rejected (401) without adding one audit row per attempt.
        if _revoke_family(db, row.family_id) > 0:
            audit.record(
                db,
                ctx,
                actor_user_id=row.user_id,
                action="auth.refresh_reuse_detected",
                entity_type="user",
                entity_id=row.user_id,
            )
        db.commit()
        raise Unauthorized("Invalid refresh token")
    user = users.get_by_id(db, row.user_id)
    if row.expires_at <= datetime.now(UTC) or user is None or not user.is_active:
        _revoke_family(db, row.family_id)
        db.commit()
        raise Unauthorized("Invalid refresh token")
    row.revoked_at = datetime.now(UTC)
    tokens = _issue(db, row.user_id, row.family_id, ctx, settings)
    audit.record(
        db,
        ctx,
        actor_user_id=row.user_id,
        action="auth.refresh",
        entity_type="user",
        entity_id=row.user_id,
    )
    db.commit()
    return tokens


def logout(db: Session, ctx: RequestContext, raw_token: str | None) -> None:
    """Idempotent: revokes the token's whole family if it exists; missing, unknown and pre-B4 tokens are ignored."""
    if raw_token is None or not is_current_refresh_token(raw_token):
        return
    row = db.scalars(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    ).first()
    if row is not None:
        _revoke_family(db, row.family_id)
        audit.record(
            db,
            ctx,
            actor_user_id=row.user_id,
            action="auth.logout",
            entity_type="user",
            entity_id=row.user_id,
        )
        db.commit()


class WrongCurrentPassword(Invalid):
    """The submitted current password is wrong (counts toward the brute-force limit)."""


def change_password(
    db: Session,
    ctx: RequestContext,
    user_id: int,
    current_password: str,
    new_password: str,
) -> None:
    """Self-service change. Ends every session (the caller signs in again with the new password)."""
    user = users.get_by_id(db, user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Invalid credentials")
    if not verify_password(user.password_hash, current_password):
        audit.record(
            db,
            ctx,
            actor_user_id=user_id,
            action="auth.change_password_failed",
            entity_type="user",
            entity_id=user_id,
            new={"reason": "bad_current_password"},
        )
        db.commit()
        raise WrongCurrentPassword("The current password is incorrect")
    problems = password_problems(new_password, user.email)
    if new_password == current_password:
        problems.append("must differ from the current password")
    if problems:
        raise Invalid("The new password " + "; ".join(problems))
    user.password_hash = hash_password(new_password)
    was_temporary = user.must_change_password
    user.must_change_password = False
    _store_lock_state(user, after_success())
    users.revoke_all_refresh_tokens(db, user_id)
    audit.record(
        db,
        ctx,
        actor_user_id=user_id,
        action="auth.change_password",
        entity_type="user",
        entity_id=user_id,
        new={"sessions_revoked": True, "was_temporary": was_temporary},
    )
    db.commit()
