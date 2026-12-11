"""Needs argon2-cffi and PyJWT (run after `uv sync`)."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.config import Settings
from app.core.exceptions import Unauthorized
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    new_refresh_token,
    verify_password,
)

S = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h/d", secret_key="k" * 40)


def test_password_hash_roundtrip() -> None:
    h = hash_password("correct horse battery staple")
    assert h.startswith("$argon2id$") and verify_password(h, "correct horse battery staple")
    assert not verify_password(h, "wrong") and not verify_password("not-a-hash", "x")
    assert not needs_rehash(h)


def test_access_token_roundtrip_and_claims() -> None:
    token, ttl = create_access_token(42, S)
    assert decode_access_token(token, S) == 42 and ttl == S.access_token_expire_minutes * 60
    claims = jwt.decode(token, options={"verify_signature": False})
    assert set(claims) >= {"sub", "exp", "iat", "jti", "iss", "typ"}
    assert "role" not in claims and "pbs_id" not in claims  # authority is never in the token


def test_expired_tampered_and_foreign_tokens_rejected() -> None:
    old, _ = create_access_token(1, S, now=datetime.now(UTC) - timedelta(hours=2))
    with pytest.raises(Unauthorized):
        decode_access_token(old, S)
    good, _ = create_access_token(1, S)
    with pytest.raises(Unauthorized):
        decode_access_token(good[:-3] + "abc", S)
    other = Settings(
        _env_file=None, database_url="postgresql+psycopg://u:p@h/d", secret_key="z" * 40
    )
    with pytest.raises(Unauthorized):
        decode_access_token(create_access_token(1, other)[0], S)


def test_a_small_clock_step_is_tolerated_but_the_leeway_is_only_5_seconds() -> None:
    """The wall clock can step back (NTP, WSL2 resync): a token issued "2 s in the future" must still work (Stage 2)."""
    from app.core.security import CLOCK_SKEW_LEEWAY

    assert CLOCK_SKEW_LEEWAY == timedelta(seconds=5)
    now = datetime.now(UTC)
    lifetime = timedelta(minutes=S.access_token_expire_minutes)
    assert (
        decode_access_token(create_access_token(7, S, now=now + timedelta(seconds=2))[0], S) == 7
    )  # iat slightly ahead
    with pytest.raises(Unauthorized):
        decode_access_token(
            create_access_token(7, S, now=now + timedelta(seconds=30))[0], S
        )  # iat far ahead
    assert (
        decode_access_token(
            create_access_token(7, S, now=now - lifetime - timedelta(seconds=2))[0], S
        )
        == 7
    )  # exp 2 s ago
    with pytest.raises(Unauthorized):
        decode_access_token(
            create_access_token(7, S, now=now - lifetime - timedelta(seconds=30))[0], S
        )  # exp 30 s ago


def test_alg_none_and_wrong_type_rejected() -> None:
    now = datetime.now(UTC)
    base = {
        "sub": "1",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "jti": "x",
        "iss": S.jwt_issuer,
    }
    with pytest.raises(Unauthorized):
        decode_access_token(jwt.encode({**base, "typ": "access"}, key="", algorithm="none"), S)
    with pytest.raises(Unauthorized):
        decode_access_token(
            jwt.encode({**base, "typ": "refresh"}, S.secret_key, algorithm="HS256"), S
        )


def test_refresh_token_hashing() -> None:
    t = new_refresh_token()
    assert len(t) >= 60 and hash_refresh_token(t) != t and len(hash_refresh_token(t)) == 64
    assert new_refresh_token() != t
