from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    pbs_id: int | None
    organization_id: int | None = None   # R2, read-only: BREB for REB accounts (server-assigned); null otherwise
    roles: list[str]
    is_active: bool
    created_at: datetime
    must_change_password: bool = False   # still holds a temporary password
    locked_until: datetime | None = None  # set only while a lockout is in force


class UserCreate(BaseModel):
    """No password field: the server generates a temporary one and shows it once. No organization field either: the server
    assigns BREB to a REB account (extra="forbid" turns a client-sent organization_id into a 422)."""

    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=64)
    pbs_id: int | None = None


class UserUpdate(BaseModel):
    """Only the fields present are changed. The email is immutable. A role change is open to a super admin and, per D-05, a PBS
    admin; a REB admin never changes a role, and no role change moves an account between BREB and a PBS (role_change_not_allowed).
    The organization is never sent (server-assigned)."""

    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    role: str | None = Field(default=None, min_length=1, max_length=64)
    pbs_id: int | None = None
    is_active: bool | None = None


class UserCreated(UserOut):
    temporary_password: str


class PasswordResetOut(BaseModel):
    user_id: int
    temporary_password: str
