"""B4: cross-site request protection for the endpoints that read the refresh cookie.

Two independent checks, both required (SameSite=Strict on the cookie is a third layer, never relied on alone):
1. the custom header `X-BPMS-CSRF: 1`. A cross-site HTML form cannot set it, and a cross-site script cannot send it
   without a CORS preflight that names it;
2. the `Origin` header must be present and equal one of CSRF_TRUSTED_ORIGINS. Missing, `null`, malformed or unlisted
   origins are refused. There is no Referer fallback.

Only the cookie endpoints use this guard; every other API route authenticates with the Authorization header, which a
browser never attaches on its own, so it has no CSRF surface.
"""

from collections.abc import Collection
from typing import Annotated

from fastapi import Depends, Request

from app.config import Settings, get_settings
from app.core.exceptions import Forbidden
from app.core.origins import normalize_origin

CSRF_HEADER = "X-BPMS-CSRF"
CSRF_HEADER_VALUE = "1"


class CsrfRejected(Forbidden):
    code = "csrf_rejected"


def csrf_problem(origin: str | None, marker: str | None, trusted: Collection[str]) -> str | None:
    """Why the request must be refused, or None. Pure: the reasons are for tests and logs, never for the client."""
    if marker != CSRF_HEADER_VALUE:
        return "missing_header"
    if origin is None or origin.strip() == "":
        return "missing_origin"
    try:
        canonical = normalize_origin(origin)
    except ValueError:
        return "invalid_origin"
    if canonical not in trusted:
        return "untrusted_origin"
    return None


def require_csrf(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    problem = csrf_problem(
        request.headers.get("Origin"),
        request.headers.get(CSRF_HEADER),
        settings.csrf_trusted_origins,
    )
    if problem is not None:
        # One public message for every reason: the client learns nothing about the allow-list.
        raise CsrfRejected(
            "This request was refused by cross-site request protection. Reload the page and try again."
        )
