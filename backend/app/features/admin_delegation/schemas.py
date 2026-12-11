from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DelegableRole = Literal[
    "PBS_OPERATOR", "PBS_REPORT_VIEWER"
]  # PBS_ADMIN, SUPER_ADMIN and REB roles are never delegable (D-05)
Action = Literal["CREATE", "EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK"]


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: DelegableRole
    action: Action


class DelegationChange(BaseModel):
    """The COMPLETE new matrix (pairs not listed are not delegated) and a reason. It applies immediately."""

    model_config = ConfigDict(extra="forbid")
    grants: list[Grant] = Field(max_length=10)
    reason: str = Field(min_length=3, max_length=500)


class DelegationVersionOut(BaseModel):
    id: int
    version_no: int
    grants: list[Grant]
    effective_from: datetime
    reason: str
    created_by: int | None
    current: bool


class DelegationCurrent(BaseModel):
    """What a PBS admin may do now (read by holders of users:manage so the UI offers only allowed actions)."""

    version_no: int
    roles: list[str]
    actions: list[str]
    grants: list[Grant]


class DelegationOverview(BaseModel):
    roles: list[str]
    actions: list[str]
    current: DelegationVersionOut
    versions: list[DelegationVersionOut]
