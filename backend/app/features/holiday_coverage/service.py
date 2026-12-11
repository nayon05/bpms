"""D-07: declared holiday-calendar coverage. Reading needs schedules:read; changing needs schedules:manage AND the SUPER_ADMIN role
(the holiday-calendar managers). Changes apply immediately and are audited."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.context import RequestContext
from app.core.exceptions import Conflict
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.holiday_coverage import repository as repo
from app.features.holiday_coverage.models import HolidayCoverageVersion as V
from app.features.holiday_coverage.schemas import (
    CoverageChange,
    CoverageOverview,
    CoverageVersionOut,
)
from app.features.schedules import rules as schedule_rules
from app.shared.db import translate_db_errors


class NothingToChange(Conflict):
    code = "nothing_to_change"


def _out(v: V, current_no: int | None) -> CoverageVersionOut:
    return CoverageVersionOut(
        id=v.id,
        version_no=v.version_no,
        covered_from=v.covered_from,
        covered_to=v.covered_to,
        effective_from=v.effective_from,
        reason=v.reason,
        created_by=v.created_by,
        current=v.version_no == current_no,
    )


def overview(db: Session, p: Principal) -> CoverageOverview:
    schedule_rules.require_read(p)
    rows = repo.versions(db)
    current_no = rows[0].version_no if rows else None
    now = db.execute(select(func.clock_timestamp())).scalar_one()
    ctx = repo.context_at(db, now, get_settings().business_timezone)
    inside = sum(1 for d in ctx.holidays if ctx.covers(d))
    return CoverageOverview(
        current=_out(rows[0], current_no) if rows else None,
        versions=[_out(v, current_no) for v in rows],
        calendar_revision=ctx.calendar_revision,
        holidays_in_coverage=inside,
    )


def change(
    db: Session, ctx: RequestContext, p: Principal, body: CoverageChange
) -> CoverageVersionOut:
    schedule_rules.require_manage(p)
    repo.lock_changes(db)
    last = repo.latest(db)
    if last is not None and (last.covered_from, last.covered_to) == (
        body.covered_from,
        body.covered_to,
    ):
        raise NothingToChange("This is already the declared coverage")
    if last is None and body.covered_from is None:
        raise NothingToChange("Nothing is declared yet; give a covered range")
    obj = V(
        version_no=(last.version_no if last else 0) + 1,
        covered_from=body.covered_from,
        covered_to=body.covered_to,
        reason=body.reason.strip(),
        created_by=p.user_id,
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()
    db.refresh(obj)

    def rng(v: V | None) -> dict[str, str | None]:
        return {
            "covered_from": v.covered_from.isoformat() if v and v.covered_from else None,
            "covered_to": v.covered_to.isoformat() if v and v.covered_to else None,
        }

    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="holiday_coverage.change",
        entity_type="holiday_coverage_version",
        entity_id=obj.id,
        old={"version_no": last.version_no if last else None, **rng(last)},
        new={"version_no": obj.version_no, **rng(obj), "reason": obj.reason},
    )
    db.commit()
    return _out(obj, obj.version_no)
