from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.context import RequestContext
from app.core.exceptions import Unauthorized
from app.core.permissions import Principal
from app.database import get_db
from app.dependencies import get_current_principal, get_current_principal_allowing_pending, get_request_context
from app.features.auth import rate_limits, service, sessions
from app.features.auth.schemas import (
    ChangePasswordRequest, CurrentSession, LoginRequest, MeResponse, RefreshRequest, RevokedSessions, SessionLookup,
    SessionOut, TokenResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])
Db = Annotated[Session, Depends(get_db)]
Ctx = Annotated[RequestContext, Depends(get_request_context)]
Cfg = Annotated[Settings, Depends(get_settings)]


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Db, ctx: Ctx, settings: Cfg) -> TokenResponse:
    rate_limits.check_login_limits(ctx.ip, body.email)
    try:
        tokens = service.login(db, ctx, settings, body.email, body.password)
    except Unauthorized:
        # only refused sign-ins use the budget
        rate_limits.record_login_failure(ctx.ip, body.email)
        raise
    rate_limits.record_login_success(ctx.ip, body.email)
    return tokens


@router.post("/refresh", response_model=TokenResponse)
def refresh(body: RefreshRequest, db: Db, ctx: Ctx, settings: Cfg) -> TokenResponse:
    rate_limits.enforce_refresh_limits(ctx.ip)
    return service.refresh(db, ctx, settings, body.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: RefreshRequest, db: Db, ctx: Ctx) -> Response:
    service.logout(db, ctx, body.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=MeResponse)
def me(principal: Annotated[Principal, Depends(get_current_principal_allowing_pending)]) -> MeResponse:
    return MeResponse(id=principal.user_id, email=principal.email, pbs_id=principal.pbs_id,
                      roles=sorted(principal.roles), permissions=sorted(principal.permissions),
                      scope=principal.scope.kind.value, scope_pbs_id=principal.scope.pbs_id,
                      extra_pbs_ids=sorted(principal.scope.granted_pbs_ids), organization_id=principal.organization_id,
                      must_change_password=principal.must_change_password)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePasswordRequest, db: Db, ctx: Ctx,
    principal: Annotated[Principal, Depends(get_current_principal_allowing_pending)],
) -> Response:
    # A stolen access token must not become unlimited guessing of the current password.
    rate_limits.check_login_limits(ctx.ip, principal.email)
    try:
        service.change_password(
            db, ctx, principal.user_id, body.current_password, body.new_password,
        )
    except service.WrongCurrentPassword:
        rate_limits.record_login_failure(ctx.ip, principal.email)
        raise
    return Response(status_code=status.HTTP_204_NO_CONTENT)



Me = Annotated[Principal, Depends(get_current_principal)]


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(db: Db, principal: Me) -> list[SessionOut]:
    """The caller's own signed-in devices (never anyone else's)."""
    return sessions.list_sessions(db, principal.user_id)


@router.post("/sessions/current", response_model=CurrentSession)
def current_session(body: SessionLookup, db: Db, principal: Me) -> CurrentSession:
    """Which listed session is this browser's. The refresh token travels in the body only, never in a URL or header."""
    return CurrentSession(id=sessions.current_session_id(db, principal.user_id, body.refresh_token))


@router.post("/sessions/revoke-others", response_model=RevokedSessions)
def revoke_other_sessions(body: SessionLookup, db: Db, ctx: Ctx, principal: Me) -> RevokedSessions:
    return RevokedSessions(revoked=sessions.revoke_other_sessions(db, ctx, principal.user_id, body.refresh_token))


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(session_id: UUID, db: Db, ctx: Ctx, principal: Me) -> Response:
    sessions.revoke_session(db, ctx, principal.user_id, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
