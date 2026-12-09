from datetime import date, datetime

from pydantic import BaseModel


class ScheduleOut(BaseModel):
    id: int  # the immutable schedule VERSION id (what entries store as schedule_version_id)
    schedule_id: int
    schedule_key: str
    version_no: int
    timezone: str
    day_start: str
    period_minutes: int
    period_convention: str
    grace_minutes: int
    late_entry_policy: str


class PeriodOut(BaseModel):
    period_number: int
    label: str
    start_at: datetime
    end_at: datetime
    deadline_at: datetime  # end + grace; a write is late only when strictly after this instant
    state: str  # NOT_ENDED | ENDED_ON_TIME_WINDOW | ENDED_LATE | SUPERSEDED (U-5: the next schedule has taken over)


class EffectiveOut(BaseModel):
    pbs_id: int
    on: date
    server_time: datetime  # the authoritative clock; the client may display it but the server alone decides lateness
    schedule: ScheduleOut
    operational_date: date
    periods: list[PeriodOut]
