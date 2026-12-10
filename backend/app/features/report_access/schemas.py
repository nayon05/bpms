from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class GrantCreate(BaseModel):
    """One granted PBS for one REB report viewer. valid_to: optional INCLUSIVE end date (Asia/Dhaka); omitted = until revoked."""

    model_config = ConfigDict(extra="forbid")
    user_id: int = Field(ge=1)
    pbs_id: int = Field(ge=1)
    valid_to: date | None = None
    reason: str = Field(min_length=3, max_length=500)


class GrantRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=500)


class GrantOut(BaseModel):
    id: int
    user_id: int
    user_email: str
    pbs_id: int
    pbs_code: str
    pbs_name: str
    valid_to: date | None
    reason: str
    granted_by: int | None
    granted_at: datetime
    revoked_at: datetime | None
    revoked_by: int | None        # NULL with revoked_at set = revoked automatically (role, organization/PBS or account change)
    revoke_reason: str | None
    state: str                    # ACTIVE | ENDED | REVOKED (business date, Asia/Dhaka, database clock)
