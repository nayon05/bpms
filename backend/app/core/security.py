"""Password hashing (Argon2id), short-lived JWT access tokens, opaque refresh tokens."""
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import Settings
from app.core.exceptions import Unauthorized

_ALGORITHM = "HS256"  # fixed; never taken from the token header
# Tolerated clock difference when checking iat/exp/nbf. The wall clock can step BACK (NTP or a WSL2 time resync); without
# leeway a token minted just before such a step is "not yet valid (iat)" for a moment. Side effect: a token stays valid up
# to this long after `exp`. Fixed (owner decision, Stage 2, 2026-12-09); not configurable.
CLOCK_SKEW_LEEWAY = timedelta(seconds=5)
_hasher = PasswordHasher()  # Argon2id with library defaults
# Verified against when the user does not exist, to keep timing similar.
DUMMY_HASH = _hasher.hash("not-a-real-password-timing-equalizer")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def create_access_token(user_id: int, settings: Settings, now: datetime | None = None) -> tuple[str, int]:
    """Token carries ONLY the user id. Roles/permissions/scope are always read from the DB."""
    now = now or datetime.now(UTC)
    lifetime = timedelta(minutes=settings.access_token_expire_minutes)
    claims = {"sub": str(user_id), "iat": now, "exp": now + lifetime, "jti": uuid.uuid4().hex,
              "iss": settings.jwt_issuer, "typ": "access"}
    return jwt.encode(claims, settings.secret_key, algorithm=_ALGORITHM), int(lifetime.total_seconds())


def decode_access_token(token: str, settings: Settings) -> int:
    try:
        claims = jwt.decode(token, settings.secret_key, algorithms=[_ALGORITHM],
                            issuer=settings.jwt_issuer, leeway=CLOCK_SKEW_LEEWAY,
                            options={"require": ["exp", "iat", "sub", "jti", "iss"]})
        if claims.get("typ") != "access":
            raise Unauthorized("Invalid token")
        return int(claims["sub"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise Unauthorized("Invalid or expired token") from exc


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
