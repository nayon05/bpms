from pydantic import BaseModel


class MetaOut(BaseModel):
    """Non-secret policy flags the UI needs (see logic.PUBLIC_SETTINGS)."""

    business_timezone: str
    allow_demand_entry: bool
    bulk_entry_max_items: int
    target_approval_require_distinct_user: bool
    report_default_statuses: list[str]   # D-02: the central eligibility policy in force (not a setting)
    eligibility_policy_version: int
