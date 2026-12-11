"""D-02: the ONE global, versioned entry-eligibility policy. Administration needs eligibility:configure AND the SUPER_ADMIN role;
`in_force` / `for_report` serve reports and ML (no principal: they only read which statuses count). The pure decisions live in
app.shared.eligibility_policy; the trigger (0030) is the backstop. The clock is the database clock."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.data_entry import service as entry_service
from app.features.eligibility import repository as repo
from app.features.eligibility.models import EligibilityPolicyVersion
from app.features.eligibility.rules import CodedConflict, CodedInvalid, require_configure
from app.features.eligibility.schemas import (
    EligibilityOverview,
    EligibilityVersionCreate,
    EligibilityVersionOut,
)
from app.shared.db import translate_db_errors
from app.shared.eligibility_policy import (
    DEFAULT_ELIGIBLE,
    ELIGIBLE_CHOICES,
    EligibilityVersion,
    canonical,
    may_cancel,
    new_version_problem,
    version_in_force,
)

_INVALID = {
    "statuses_invalid",
    "effective_in_past",
}  # 422: the request itself is wrong; the others are 409


@dataclass(frozen=True)
class ReportEligibility:
    """What a report counted: the statuses used, the policy version in force, and whether the caller chose other statuses."""

    statuses: tuple[str, ...]
    policy_version: int
    policy_statuses: tuple[str, ...]
    overridden: bool


def to_pure(v: EligibilityPolicyVersion) -> EligibilityVersion:
    return EligibilityVersion(
        version_no=v.version_no, effective_from=v.effective_from, statuses=tuple(v.statuses)
    )


def in_force(db: Session, instant: datetime | None = None) -> EligibilityVersion:
    """The policy at `instant` (default: now on the database clock)."""
    at = instant if instant is not None else entry_service.server_now(db)
    return version_in_force([to_pure(v) for v in repo.versions(db)], at)


def for_report(db: Session, requested: tuple[str, ...]) -> ReportEligibility:
    """`requested` = the statuses already parsed from the request ((): none given, use the policy). A requested set equal to the
    policy is not an override (a screen may send the defaults explicitly)."""
    policy = in_force(db)
    used = requested or canonical(policy.statuses)
    return ReportEligibility(
        statuses=used,
        policy_version=policy.version_no,
        policy_statuses=canonical(policy.statuses),
        overridden=set(used) != set(policy.statuses),
    )


def _out(
    v: EligibilityPolicyVersion, current_no: int, now: datetime, first_no: int
) -> EligibilityVersionOut:
    state = (
        "SCHEDULED"
        if v.effective_from > now
        else "CURRENT"
        if v.version_no == current_no
        else "HISTORICAL"
    )
    return EligibilityVersionOut(
        id=v.id,
        version_no=v.version_no,
        statuses=list(canonical(v.statuses)),
        effective_from=v.effective_from,
        reason=v.reason,
        created_by=v.created_by,
        created_at=v.created_at,
        state=state,
        cancellable=may_cancel(to_pure(v), now, first_no),
    )


def overview(db: Session, p: Principal) -> EligibilityOverview:
    require_configure(p)
    now = entry_service.server_now(db)
    rows = repo.versions(db)
    current = version_in_force([to_pure(v) for v in rows], now)
    first_no = rows[0].version_no
    outs = [_out(v, current.version_no, now, first_no) for v in rows]
    return EligibilityOverview(
        server_time=now,
        choices=list(ELIGIBLE_CHOICES),
        default=list(DEFAULT_ELIGIBLE),
        current=next(o for o in outs if o.version_no == current.version_no),
        versions=outs,
    )


def create_version(
    db: Session, ctx: RequestContext, p: Principal, body: EligibilityVersionCreate
) -> EligibilityVersionOut:
    require_configure(p)
    repo.lock_changes(db)  # concurrent changes queue here, so each sees the previous one
    now = entry_service.server_now(db)
    rows = repo.versions(db)
    problem = new_version_problem(
        [to_pure(v) for v in rows], list(body.statuses), body.effective_from, now
    )
    if problem:
        code, message = problem
        raise (CodedInvalid if code in _INVALID else CodedConflict)(code, message)
    obj = EligibilityPolicyVersion(
        version_no=rows[-1].version_no + 1,
        statuses=list(canonical(body.statuses)),
        effective_from=body.effective_from,
        reason=body.reason.strip(),
        created_by=p.user_id,
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()  # the trigger and the constraints are the backstop
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="eligibility_version.create",
        entity_type="entry_eligibility_policy_version",
        entity_id=obj.id,
        new=audit.snapshot(obj),
    )
    db.commit()
    current = version_in_force([to_pure(v) for v in rows], now)
    return _out(obj, current.version_no, now, rows[0].version_no)


def cancel_version(db: Session, ctx: RequestContext, p: Principal, version_id: int) -> None:
    require_configure(p)
    repo.lock_changes(db)
    now = entry_service.server_now(db)
    obj = repo.version(db, version_id)
    if obj is None:
        raise NotFound("Eligibility policy version not found")
    first_no = repo.versions(db)[0].version_no
    if not may_cancel(to_pure(obj), now, first_no):
        raise CodedConflict(
            "eligibility_version_in_force",
            "Only a policy version that has not taken effect yet can be "
            "cancelled (the baseline and any effective version are history)",
        )
    old = audit.snapshot(obj)
    with translate_db_errors():
        db.delete(obj)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="eligibility_version.cancel",
        entity_type="entry_eligibility_policy_version",
        entity_id=version_id,
        old=old,
    )
    db.commit()
