"""Authentication/authorization dependencies. Scope and permissions come from the DB, never the client."""

import ipaddress
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.client_ip import Network, parse_networks, resolve_client_ip
from app.core.context import RequestContext
from app.core.exceptions import PasswordChangeRequired, Unauthorized
from app.core.logging import request_id_var
from app.core.permissions import Perm, Principal
from app.core.security import decode_access_token
from app.database import get_db
from app.features.users.repository import load_principal

_bearer = HTTPBearer(auto_error=False)


def _valid_ip(value: str | None) -> str | None:
    """audit_logs.ip_address is INET: store only syntactically valid addresses."""
    try:
        return str(ipaddress.ip_address(value)) if value else None
    except ValueError:
        return None


@lru_cache
def _trusted_proxies() -> tuple[Network, ...]:
    return parse_networks(get_settings().trusted_proxies)


def get_request_context(request: Request) -> RequestContext:
    # The direct peer is the client unless it is a configured trusted proxy, in which case the
    # X-Forwarded-For header it set is believed (see app/core/client_ip.py). Empty by default.
    peer = request.client.host if request.client else None
    ip = resolve_client_ip(peer, request.headers.get("x-forwarded-for"), _trusted_proxies())
    return RequestContext(
        ip=_valid_ip(ip),
        user_agent=request.headers.get("user-agent"),
        request_id=request_id_var.get(),
    )


def get_current_principal_allowing_pending(
    db: Annotated[Session, Depends(get_db)],
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    """Authenticate WITHOUT enforcing the forced password change.

    Only `GET /auth/me` and `POST /auth/change-password` may use this (tests/unit/test_route_security.py fails
    for any other route): a person holding a temporary password must be able to see who they are and change it.
    Everything else uses get_current_principal / require_permission, which refuse such a person.
    """
    if creds is None:
        raise Unauthorized()
    user_id = decode_access_token(creds.credentials, get_settings())
    principal = load_principal(db, user_id)
    if principal is None:
        raise Unauthorized("Invalid or expired token")
    return principal


def get_current_principal(
    principal: Annotated[Principal, Depends(get_current_principal_allowing_pending)],
) -> Principal:
    if principal.must_change_password:
        raise PasswordChangeRequired()
    return principal


def require_permission(perm: Perm) -> Callable[..., Principal]:
    def dependency(principal: Annotated[Principal, Depends(get_current_principal)]) -> Principal:
        principal.require(perm)
        return principal

    return dependency


# Convenience aliases for routers.
Db = Annotated[Session, Depends(get_db)]
Ctx = Annotated[RequestContext, Depends(get_request_context)]
ReadMaster = Annotated[Principal, Depends(require_permission(Perm.MASTER_DATA_READ))]
ManageMaster = Annotated[Principal, Depends(require_permission(Perm.MASTER_DATA_MANAGE))]
ReadUsers = Annotated[Principal, Depends(require_permission(Perm.USERS_READ))]
ManageUsers = Annotated[Principal, Depends(require_permission(Perm.USERS_MANAGE))]
ReadAudit = Annotated[Principal, Depends(require_permission(Perm.AUDIT_READ))]
ReadSchedules = Annotated[Principal, Depends(require_permission(Perm.SCHEDULES_READ))]
ManageSchedules = Annotated[Principal, Depends(require_permission(Perm.SCHEDULES_MANAGE))]
