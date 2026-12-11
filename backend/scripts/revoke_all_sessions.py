"""End every live refresh-token session (B4 deployment step: force re-login). Dry run by default.

Usage (from backend/):  uv run python -m scripts.revoke_all_sessions [--apply]

Why: B4 moves the refresh token into an HttpOnly cookie. Pre-B4 tokens (kept by browsers in sessionStorage) are already
refused by shape (app.core.security.is_current_refresh_token), but their rows would stay "live" until they expire and
would be listed as signed-in devices. Run this ONCE when the B4 release goes live so the database matches reality.
It never deletes a row: it sets revoked_at, exactly as sign-out does, and writes ONE audit row with the count. Access
tokens already issued keep working until they expire (ACCESS_TOKEN_EXPIRE_MINUTES). Nothing here prints a token or hash.
Safe to repeat: a second run finds nothing live.
"""

import argparse
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (mapper registration)
from app.core.context import RequestContext
from app.database import get_engine
from app.features.audit import service as audit
from app.features.auth.models import RefreshToken

CTX = RequestContext(user_agent="cli:revoke_all_sessions")


def live_counts(db: Session) -> tuple[int, int, int]:
    """(live tokens, sessions = token families, accounts) not yet revoked or expired."""
    live = [RefreshToken.revoked_at.is_(None), RefreshToken.expires_at > datetime.now(UTC)]
    row = db.execute(
        select(
            func.count(),
            func.count(func.distinct(RefreshToken.family_id)),
            func.count(func.distinct(RefreshToken.user_id)),
        ).where(*live)
    ).one()
    return int(row[0]), int(row[1]), int(row[2])


def revoke_all(db: Session) -> int:
    """Revoke every unrevoked token (expired ones too, so nothing can ever be revived). Returns the number revoked."""
    result = db.execute(
        update(RefreshToken)
        .where(RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    return int(getattr(result, "rowcount", 0) or 0)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m scripts.revoke_all_sessions", description=__doc__.splitlines()[0]
    )
    ap.add_argument(
        "--apply", action="store_true", help="revoke (default: dry run, nothing is changed)"
    )
    args = ap.parse_args(argv)
    with Session(get_engine()) as db:
        tokens, sessions, accounts = live_counts(db)
        print(f"live sessions: {sessions} ({tokens} tokens) across {accounts} account(s)")
        if not args.apply:
            print("dry run: nothing changed; re-run with --apply to end them all")
            return 0
        revoked = revoke_all(db)
        audit.record(
            db,
            CTX,
            actor_user_id=None,
            action="auth.all_sessions_revoked",
            entity_type="system",
            new={
                "reason": "B4 refresh cookie release: force re-login",
                "tokens_revoked": revoked,
                "live_sessions": sessions,
                "accounts": accounts,
            },
        )
        db.commit()
        print(f"revoked {revoked} token(s); every user must sign in again")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
