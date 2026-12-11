from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import Settings
from app.core.exceptions import Invalid
from app.core.permissions import Principal
from app.features.data_entry import periods as pr
from app.features.data_entry import repository as entry_repo
from app.features.data_entry import service as entry_service
from app.features.operational_schedules.models import OperationalSchedule
from app.features.operational_time.schemas import EffectiveOut, PeriodOut, ScheduleOut
from app.shared.grace import grace_in_force


def effective(
    db: Session, p: Principal, settings: Settings, pbs_id: int | None, on: date | None
) -> EffectiveOut:
    """The schedule a PBS works under on a date and the state of each period now, for the entry screen.

    Scope comes from the authenticated user: a scoped user gets their own PBS (another PBS is 404, existence not leaked);
    a Super Admin must name the PBS. The server clock is read here; the client never supplies one."""
    p.scope.ensure_visible()
    effective_pbs = p.scope.restrict_pbs_id(pbs_id)
    if effective_pbs is None:
        raise Invalid("pbs_id is required")
    now = entry_service.server_now(db)
    day = on or now.astimezone(ZoneInfo(settings.business_timezone)).date()
    version = entry_repo.schedule_version_on(db, effective_pbs, day)
    if version is None:
        raise pr.OperationalScheduleNotFound(
            f"No operational schedule applies to this PBS on {day.isoformat()}"
        )
    profile = pr.profile_from_version(version)
    grace = entry_repo.grace_versions(db)
    grace_now = grace_in_force(
        grace, now
    ).grace_minutes  # the global grace (U-10) at this moment; the schedule's own column is legacy
    schedule = db.get(OperationalSchedule, version.schedule_id)
    key = schedule.schedule_key if schedule is not None else ""
    return EffectiveOut(
        pbs_id=effective_pbs,
        on=day,
        server_time=now.astimezone(ZoneInfo(profile.timezone)),
        schedule=ScheduleOut(
            id=version.id,
            schedule_id=version.schedule_id,
            schedule_key=key,
            version_no=version.version_no,
            timezone=version.timezone,
            day_start=f"{version.day_start_minute // 60:02d}:{version.day_start_minute % 60:02d}",
            period_minutes=version.period_minutes,
            period_convention=version.period_convention,
            grace_minutes=grace_now,
            late_entry_policy=version.late_entry_policy,
        ),
        operational_date=day,
        periods=[
            PeriodOut(
                period_number=s.period_number,
                label=s.label,
                start_at=s.start_at,
                end_at=s.end_at,
                deadline_at=s.deadline_at,
                state=s.state,
            )
            for s in pr.describe_day(
                profile, day, now, grace, entry_service.takeover_at(db, effective_pbs, day)
            )
        ],
    )
