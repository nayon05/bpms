from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.context import RequestContext
from app.core.exceptions import Unauthorized
from app.core.permissions import Principal
from app.database import get_db
from app.dependencies import (
    get_current_principal,
    get_current_principal_allowing_pending,
    get_request_context,
)
from app.features.auth import rate_limits, service, sessions
from app.features.auth.cookies import (
    REFRESH_COOKIE,
    clear_refresh_cookie,
    clear_refresh_cookie_header,
    set_refresh_cookie,
)
from app.features.auth.csrf import require_csrf
from app.features.auth.schemas import (
    ChangePasswordRequest,
    CurrentSession,
    LoginRequest,
    MeResponse,
    RevokedSessions,
    SessionOut,
    TokenResponse,
)
from app.features.pbs.models import Pbs

router = APIRouter(prefix="/auth", tags=["auth"])
Db = Annotated[Session, Depends(get_db)]
Ctx = Annotated[RequestContext, Depends(get_request_context)]
Cfg = Annotated[Settings, Depends(get_settings)]
# B4: the refresh token is read ONLY from the HttpOnly cookie; every route that reads it also runs the CSRF guard.
RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]
CSRF = [Depends(require_csrf)]


@router.post("/login", response_model=TokenResponse, dependencies=CSRF)
def login(body: LoginRequest, db: Db, ctx: Ctx, settings: Cfg, response: Response) -> TokenResponse:
    rate_limits.check_login_limits(ctx.ip, body.email)
    try:
        issued = service.login(db, ctx, settings, body.email, body.password)
    except Unauthorized:
        # only refused sign-ins use the budget
        rate_limits.record_login_failure(ctx.ip, body.email)
        raise
    rate_limits.record_login_success(ctx.ip, body.email)
    set_refresh_cookie(response, issued.refresh_token, settings)
    return issued.response


@router.post("/refresh", response_model=TokenResponse, dependencies=CSRF)
def refresh(
    db: Db, ctx: Ctx, settings: Cfg, response: Response, refresh_token: RefreshCookie = None
) -> TokenResponse:
    rate_limits.enforce_refresh_limits(ctx.ip)
    try:
        issued = service.refresh(db, ctx, settings, refresh_token)
    except Unauthorized as exc:
        # A refused cookie is useless: tell the browser to drop it (same attributes as when it was set).
        denied = Unauthorized(exc.message)
        denied.headers["set-cookie"] = clear_refresh_cookie_header(settings)
        raise denied from None
    set_refresh_cookie(response, issued.refresh_token, settings)
    return issued.response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=CSRF)
def logout(db: Db, ctx: Ctx, settings: Cfg, refresh_token: RefreshCookie = None) -> Response:
    service.logout(db, ctx, refresh_token)
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_refresh_cookie(out, settings)
    return out


@router.get("/me", response_model=MeResponse)
def me(
    principal: Annotated[Principal, Depends(get_current_principal_allowing_pending)], db: Db
) -> MeResponse:
    pbs_name = (
        None
        if principal.pbs_id is None
        else db.scalar(select(Pbs.name).where(Pbs.id == principal.pbs_id))
    )
    return MeResponse(
        id=principal.user_id,
        email=principal.email,
        pbs_id=principal.pbs_id,
        roles=sorted(principal.roles),
        permissions=sorted(principal.permissions),
        scope=principal.scope.kind.value,
        scope_pbs_id=principal.scope.pbs_id,
        extra_pbs_ids=sorted(principal.scope.granted_pbs_ids),
        organization_id=principal.organization_id,
        pbs_name=pbs_name,
        must_change_password=principal.must_change_password,
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePasswordRequest,
    db: Db,
    ctx: Ctx,
    settings: Cfg,
    principal: Annotated[Principal, Depends(get_current_principal_allowing_pending)],
) -> Response:
    # A stolen access token must not become unlimited guessing of the current password.
    rate_limits.check_login_limits(ctx.ip, principal.email)
    try:
        service.change_password(
            db,
            ctx,
            principal.user_id,
            body.current_password,
            body.new_password,
        )
    except service.WrongCurrentPassword:
        rate_limits.record_login_failure(ctx.ip, principal.email)
        raise
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_refresh_cookie(out, settings)  # every session was ended, this browser's included
    return out


Me = Annotated[Principal, Depends(get_current_principal)]


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(db: Db, principal: Me) -> list[SessionOut]:
    """The caller's own signed-in devices (never anyone else's)."""
    return sessions.list_sessions(db, principal.user_id)


@router.post("/sessions/current", response_model=CurrentSession, dependencies=CSRF)
def current_session(db: Db, principal: Me, refresh_token: RefreshCookie = None) -> CurrentSession:
    """Which listed session is this browser's, identified by its HttpOnly refresh cookie (never by a client-sent value)."""
    return CurrentSession(id=sessions.current_session_id(db, principal.user_id, refresh_token))


@router.post("/sessions/revoke-others", response_model=RevokedSessions, dependencies=CSRF)
def revoke_other_sessions(
    db: Db, ctx: Ctx, principal: Me, refresh_token: RefreshCookie = None
) -> RevokedSessions:
    return RevokedSessions(
        revoked=sessions.revoke_other_sessions(db, ctx, principal.user_id, refresh_token)
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(session_id: UUID, db: Db, ctx: Ctx, principal: Me) -> Response:
    sessions.revoke_session(db, ctx, principal.user_id, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
