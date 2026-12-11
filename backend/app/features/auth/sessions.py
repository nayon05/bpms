"""B7: a person's own signed-in sessions (one per refresh-token family).

Rotation revokes the previous token, so a live session has exactly one live token. Everything here is scoped to the
authenticated user: another user's session id is indistinguishable from an unknown one (404). Revoking a session ends
its refresh token family immediately; an access token already issued keeps working until it expires (minutes).
Nothing here returns, logs or audits a token or token hash.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import NotFound, Unauthorized
from app.core.security import hash_refresh_token, is_current_refresh_token
from app.features.audit import service as audit
from app.features.auth.models import RefreshToken as RT
from app.features.auth.schemas import SessionOut
from app.features.auth.service import _revoke_family


def _live(user_id: int) -> list[Any]:
    return [RT.user_id == user_id, RT.revoked_at.is_(None), RT.expires_at > datetime.now(UTC)]


def list_sessions(db: Session, user_id: int) -> list[SessionOut]:
    live = list(db.scalars(select(RT).where(*_live(user_id)).order_by(RT.created_at.desc())))
    if not live:
        return []
    families = [t.family_id for t in live]
    first = dict(
        db.execute(
            select(RT.family_id, func.min(RT.created_at))
            .where(RT.family_id.in_(families))
            .group_by(RT.family_id)
        )
        .tuples()
        .all()
    )
    return [
        SessionOut(
            id=t.family_id,
            signed_in_at=first[t.family_id],
            last_active_at=t.created_at,
            expires_at=t.expires_at,
            ip_address=str(t.ip_address) if t.ip_address else None,
            user_agent=t.user_agent,
        )
        for t in live
    ]


def current_session_id(db: Session, user_id: int, raw_refresh_token: str | None) -> uuid.UUID:
    """The session a refresh token (from the HttpOnly cookie) belongs to, only if it is live and the caller's own."""
    if raw_refresh_token is None or not is_current_refresh_token(raw_refresh_token):
        raise Unauthorized("Invalid refresh token")
    row = db.scalars(
        select(RT).where(RT.token_hash == hash_refresh_token(raw_refresh_token), *_live(user_id))
    ).first()
    if row is None:
        raise Unauthorized("Invalid refresh token")
    return row.family_id


def revoke_session(db: Session, ctx: RequestContext, user_id: int, session_id: uuid.UUID) -> None:
    owned = db.scalars(
        select(RT.id)
        .where(RT.family_id == session_id, RT.user_id == user_id, RT.revoked_at.is_(None))
        .limit(1)
    ).first()
    if owned is None:
        raise NotFound("Session not found")
    _revoke_family(db, session_id)
    audit.record(
        db,
        ctx,
        actor_user_id=user_id,
        action="auth.session_revoked",
        entity_type="user",
        entity_id=user_id,
        new={"session_id": str(session_id)},
    )
    db.commit()


def revoke_other_sessions(
    db: Session, ctx: RequestContext, user_id: int, raw_refresh_token: str | None
) -> int:
    keep = current_session_id(db, user_id, raw_refresh_token)
    others = {
        f
        for (f,) in db.execute(
            select(RT.family_id).where(*_live(user_id), RT.family_id != keep).distinct()
        )
    }
    revoked = sum(1 for f in others if _revoke_family(db, f) > 0)
    audit.record(
        db,
        ctx,
        actor_user_id=user_id,
        action="auth.other_sessions_revoked",
        entity_type="user",
        entity_id=user_id,
        new={"revoked": revoked},
    )
    db.commit()
    return revoked
