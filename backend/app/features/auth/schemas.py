from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    """B4: the refresh token is NOT here; it is set as the HttpOnly `bpms_refresh` cookie (features/auth/cookies.py)."""

    access_token: str
    token_type: str = "bearer"  # noqa: S105 - the OAuth 2 token type name, not a secret
    expires_in: int


class MeResponse(BaseModel):
    id: int
    email: str
    pbs_id: int | None
    roles: list[str]
    permissions: list[str]
    scope: str
    scope_pbs_id: int | None
    # PBS a REB_REPORT_VIEWER (scope GRANTED) may read now; empty for every other scope. Field name kept from D-04 for the
    # frontend until R4.
    extra_pbs_ids: list[int] = []
    organization_id: int | None = (
        None  # 0039: BREB for REB roles; null for SUPER_ADMIN and PBS roles (their PBS is pbs_id)
    )
    pbs_name: str | None = (
        None  # display only: the name of pbs_id (null when the account has no PBS)
    )
    # True while the account holds an administrator-issued temporary password (everything but this endpoint and
    # POST /auth/change-password answers 403 password_change_required until it is changed).
    must_change_password: bool = False


class SessionOut(BaseModel):
    """One signed-in device/browser = one refresh-token family. `id` is an opaque identifier, never a token."""

    id: UUID
    signed_in_at: datetime
    last_active_at: datetime
    expires_at: datetime
    ip_address: str | None
    user_agent: str | None


class CurrentSession(BaseModel):
    id: UUID


class RevokedSessions(BaseModel):
    revoked: int
