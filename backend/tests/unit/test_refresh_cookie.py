"""B4 pure parts: origin rules, the CSRF decision, configuration safety, token format, cookie wiring. No database."""

import secrets

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.core.origins import is_loopback_http, normalize_origin
from app.core.security import REFRESH_TOKEN_PREFIX, is_current_refresh_token, new_refresh_token
from app.features.auth.cookies import COOKIE_PATH, REFRESH_COOKIE, clear_refresh_cookie_header
from app.features.auth.csrf import CSRF_HEADER, csrf_problem, require_csrf

BASE = {"database_url": "postgresql+psycopg://u:p@localhost/db", "secret_key": "k" * 40}


# ---------------------------------------------------------------- origins


@pytest.mark.parametrize(
    "raw,canonical",
    [
        ("https://BPMS.example.org", "https://bpms.example.org"),
        ("https://bpms.example.org:443", "https://bpms.example.org"),
        ("http://localhost:5173", "http://localhost:5173"),
        ("http://127.0.0.1:80", "http://127.0.0.1"),
        ("http://[::1]:8080", "http://[::1]:8080"),
        ("  https://a.example  ", "https://a.example"),
    ],
)
def test_origins_are_normalised(raw: str, canonical: str) -> None:
    assert normalize_origin(raw) == canonical


@pytest.mark.parametrize(
    "bad",
    [
        "*",
        "https://*.example.org",
        "",
        "null",
        "ftp://a.example",
        "https://a.example/",
        "https://a.example/path",
        "https://a.example?x=1",
        "https://u:p@a.example",
        "https://a.example:99999",
        "a.example",
        "https://",
    ],
)
def test_anything_but_one_exact_origin_is_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        normalize_origin(bad)


def test_only_plain_http_loopback_counts_as_development() -> None:
    assert all(
        is_loopback_http(o)
        for o in ("http://localhost:5173", "http://127.0.0.1:8080", "http://[::1]")
    )
    assert not any(
        is_loopback_http(o)
        for o in (
            "https://localhost",
            "http://10.0.0.5",
            "http://bpms.local",
            "http://localhost.evil.example",
        )
    )


# ---------------------------------------------------------------- CSRF decision

TRUSTED = ["https://bpms.example.org"]


@pytest.mark.parametrize(
    "origin,marker,problem",
    [
        ("https://bpms.example.org", "1", None),
        ("https://BPMS.example.org:443", "1", None),  # the same origin, written differently
        ("https://bpms.example.org", None, "missing_header"),
        ("https://bpms.example.org", "true", "missing_header"),
        (None, "1", "missing_origin"),
        ("", "1", "missing_origin"),
        ("null", "1", "invalid_origin"),
        ("https://bpms.example.org/", "1", "invalid_origin"),
        ("https://evil.example", "1", "untrusted_origin"),
        ("http://bpms.example.org", "1", "untrusted_origin"),
        ("https://bpms.example.org.evil.example", "1", "untrusted_origin"),
    ],
)
def test_csrf_needs_the_header_and_a_trusted_origin(
    origin: str | None, marker: str | None, problem: str | None
) -> None:
    assert csrf_problem(origin, marker, TRUSTED) == problem


def test_nothing_is_trusted_by_an_empty_allow_list() -> None:
    assert csrf_problem("https://bpms.example.org", "1", []) == "untrusted_origin"


def test_the_csrf_header_name_is_the_documented_one() -> None:
    assert CSRF_HEADER == "X-BPMS-CSRF"


# ---------------------------------------------------------------- configuration safety


def test_defaults_are_secure() -> None:
    s = Settings(**BASE, csrf_trusted_origins=["https://bpms.example.org"])
    assert s.refresh_cookie_secure is True


@pytest.mark.parametrize(
    "origins",
    [
        ["https://bpms.example.org"],
        ["http://bpms.internal"],
        ["http://10.1.2.3:8080"],
        ["http://localhost:5173", "https://bpms.example.org"],
        [],
    ],
)
def test_an_insecure_cookie_is_refused_for_anything_but_loopback_development(
    origins: list[str],
) -> None:
    with pytest.raises(ValidationError, match="REFRESH_COOKIE_SECURE=false"):
        Settings(**BASE, refresh_cookie_secure=False, csrf_trusted_origins=origins)


def test_an_insecure_cookie_is_allowed_for_loopback_development() -> None:
    s = Settings(
        **BASE,
        refresh_cookie_secure=False,
        csrf_trusted_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    )
    assert s.csrf_trusted_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]


@pytest.mark.parametrize(
    "bad", [["*"], ["https://*.example.org"], ["https://bpms.example.org/app"]]
)
def test_trusted_origins_must_be_exact(bad: list[str]) -> None:
    with pytest.raises(ValidationError):
        Settings(**BASE, csrf_trusted_origins=bad)


def test_the_api_refuses_to_start_without_trusted_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import main

    monkeypatch.setattr(main, "get_settings", lambda: Settings(**BASE, csrf_trusted_origins=[]))
    with pytest.raises(RuntimeError, match="CSRF_TRUSTED_ORIGINS"):
        main.create_app()


# ---------------------------------------------------------------- token format (force re-login)


def test_new_tokens_carry_the_prefix_and_old_ones_never_can() -> None:
    t = new_refresh_token()
    assert t.startswith(REFRESH_TOKEN_PREFIX) and is_current_refresh_token(t)
    for _ in range(200):
        assert not is_current_refresh_token(
            secrets.token_urlsafe(48)
        )  # a pre-B4 token never has a '.'
    for bad in (
        None,
        "",
        REFRESH_TOKEN_PREFIX,
        REFRESH_TOKEN_PREFIX + "a" * 63,
        REFRESH_TOKEN_PREFIX + "a" * 65,
        REFRESH_TOKEN_PREFIX + "a" * 63 + "!",
        REFRESH_TOKEN_PREFIX + "é" * 64,
    ):
        assert not is_current_refresh_token(bad)


def test_issued_tokens_never_print_the_raw_token() -> None:
    from app.features.auth.schemas import TokenResponse
    from app.features.auth.service import IssuedTokens

    t = new_refresh_token()
    issued = IssuedTokens(TokenResponse(access_token="a", expires_in=1), t)
    assert t not in repr(issued) and t not in str(issued)
    assert "refresh_token" not in TokenResponse.model_fields


# ---------------------------------------------------------------- wiring


def _openapi_paths() -> dict[str, dict[str, dict]]:  # type: ignore[type-arg]
    from app.main import create_app

    return create_app().openapi()["paths"]


def test_the_cookie_path_is_where_the_auth_router_is_mounted() -> None:
    paths = _openapi_paths()
    for name in ("login", "refresh", "logout", "sessions/current", "sessions/revoke-others"):
        assert f"{COOKIE_PATH}/{name}" in paths


def test_every_route_that_reads_the_refresh_cookie_runs_the_csrf_guard() -> None:
    from fastapi.routing import APIRoute

    from app.features.auth.router import router as auth_router

    readers = sorted(
        path
        for path, ops in _openapi_paths().items()
        for op in ops.values()
        if any(
            p.get("in") == "cookie" and p.get("name") == REFRESH_COOKIE
            for p in op.get("parameters", [])
        )
    )
    assert readers == sorted(
        f"{COOKIE_PATH}/{n}"
        for n in ("refresh", "logout", "sessions/current", "sessions/revoke-others")
    )
    guarded = {
        "/api/v1" + r.path
        for r in auth_router.routes
        if isinstance(r, APIRoute) and any(d.call is require_csrf for d in r.dependant.dependencies)
    }
    assert set(readers) <= guarded  # a cookie reader outside the auth router fails here
    assert f"{COOKIE_PATH}/login" in guarded  # login sets the cookie: login CSRF is refused too


def test_the_cookie_is_cleared_with_the_attributes_it_was_set_with() -> None:
    header = clear_refresh_cookie_header(
        Settings(**BASE, csrf_trusted_origins=["https://bpms.example.org"])
    )
    assert (
        header.startswith(f"{REFRESH_COOKIE}=")
        and "Max-Age=0" in header
        and f"Path={COOKIE_PATH}" in header
    )
    assert "HttpOnly" in header and "Secure" in header and "SameSite=strict" in header
