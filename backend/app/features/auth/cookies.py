"""B4: the refresh token travels only in this HttpOnly cookie; it never appears in a JSON body, URL or log.

Attributes: HttpOnly; SameSite=Strict; Path=/api/v1/auth (sent to the auth endpoints only); no Domain (host-only);
Secure unless settings allow plain-HTTP loopback development (config.Settings._cookie_security_is_consistent);
Max-Age = the refresh token's own lifetime, so the browser forgets it when the server would refuse it anyway.
"""

from starlette.responses import Response

from app.config import Settings

REFRESH_COOKIE = "bpms_refresh"
COOKIE_PATH = (
    "/api/v1/auth"  # the auth router is mounted at /api/v1 + /auth (main.create_app); unit-tested
)


def set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        raw_token,
        max_age=settings.refresh_token_expire_days * 86400,
        path=COOKIE_PATH,
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    """Same name, path and attributes as when set, or a browser keeps the old cookie."""
    response.delete_cookie(
        REFRESH_COOKIE,
        path=COOKIE_PATH,
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )


def clear_refresh_cookie_header(settings: Settings) -> str:
    """The Set-Cookie value that clears the cookie, for error responses built by the AppError handler."""
    r = Response()
    clear_refresh_cookie(r, settings)
    return r.headers["set-cookie"]
