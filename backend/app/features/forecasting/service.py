from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.context import RequestContext
from app.core.exceptions import Conflict, Forbidden, Invalid, NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.eligibility import service as eligibility
from app.features.forecasting import repository as repo
from app.features.forecasting.models import TargetDefinition as T
from app.features.forecasting.schemas import (
    ApproveRequest,
    DataQualityResponse,
    RetireRequest,
    TargetBrief,
    TargetCreate,
    TargetUpdate,
)
from app.features.pbs import repository as pbs_repo
from app.ml import quality
from app.ml.dataset import DatasetConfig
from app.ml.extract import build_dataset
from app.ml.target import (
    DECIDED_HOUR_CONVENTION,
    SpecError,
    TargetStatus,
    check_hour_convention,
    check_no_mixed_demand,
    check_semantics,
)
from app.shared.db import translate_db_errors
from app.shared.eligibility_policy import canonical
from app.shared.limits import MAX_QUALITY_DAYS
from app.shared.pagination import PageParams, paginate


def list_targets(
    db: Session, params: PageParams, name: str | None, status: str | None
) -> tuple[list[T], int]:
    rows, total = paginate(db, repo.list_stmt(name, status), params)
    return [r[0] for r in rows], total


def get_target(db: Session, target_id: int) -> T:
    obj = repo.get(db, target_id)
    if obj is None:
        raise NotFound("Target definition not found")
    return obj


def create_target(db: Session, ctx: RequestContext, p: Principal, body: TargetCreate) -> T:
    data = body.model_dump(mode="json")
    if data.get("eligible_statuses") is None:  # D-02: default to the central policy in force now
        data["eligible_statuses"] = list(canonical(eligibility.in_force(db).statuses))
    obj = T(**data, version=repo.next_version(db, body.name), created_by=p.user_id)
    with translate_db_errors():
        db.add(obj)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="target.create",
        entity_type="ml_target_definition",
        entity_id=obj.id,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj


def update_target(
    db: Session, ctx: RequestContext, p: Principal, target_id: int, body: TargetUpdate
) -> T:
    obj = repo.get(db, target_id, lock=True)
    if obj is None:
        raise NotFound("Target definition not found")
    if obj.status != TargetStatus.DRAFT.value:
        raise Conflict("Only DRAFT target definitions can be edited; create a new version instead")
    changes = body.model_dump(exclude_unset=True, mode="json")
    if any(v is None for k, v in changes.items() if k != "hour_convention"):
        raise Invalid("Fields cannot be set to null (except hour_convention)")
    old = audit.snapshot(obj)
    for k, v in changes.items():
        setattr(obj, k, v)
    try:
        check_semantics(obj.source_semantics, obj.spec)
    except SpecError as exc:
        raise Invalid(str(exc)) from exc
    with translate_db_errors():
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="target.update",
        entity_type="ml_target_definition",
        entity_id=obj.id,
        old=old,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj


def approve_target(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    settings: Settings,
    target_id: int,
    body: ApproveRequest,
) -> T:
    obj = repo.get(db, target_id, lock=True)
    if obj is None:
        raise NotFound("Target definition not found")
    if obj.status != TargetStatus.DRAFT.value:
        raise Conflict(f"Target definition is {obj.status}; only DRAFT definitions can be approved")
    if settings.target_approval_require_distinct_user and obj.created_by == p.user_id:
        raise Forbidden("The approver must be a different user from the creator of the definition")
    try:
        check_no_mixed_demand(
            obj.spec
        )  # DEM-1: an existing demand_mw definition can never become approved
    except SpecError as exc:
        raise Invalid(str(exc)) from exc
    old = audit.snapshot(obj)
    obj.hour_convention = body.hour_convention.value
    obj.approval_note = body.approval_note.strip()
    obj.approved_by = p.user_id
    obj.approved_at = datetime.now(UTC)
    obj.status = TargetStatus.APPROVED.value
    with translate_db_errors():
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="target.approve",
        entity_type="ml_target_definition",
        entity_id=obj.id,
        old=old,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj


def retire_target(
    db: Session, ctx: RequestContext, p: Principal, target_id: int, body: RetireRequest
) -> T:
    obj = repo.get(db, target_id, lock=True)
    if obj is None:
        raise NotFound("Target definition not found")
    if obj.status != TargetStatus.APPROVED.value:
        raise Conflict("Only APPROVED target definitions can be retired")
    old = audit.snapshot(obj)
    obj.status = TargetStatus.RETIRED.value
    obj.retired_at = datetime.now(UTC)
    with translate_db_errors():
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="target.retire",
        entity_type="ml_target_definition",
        entity_id=obj.id,
        old=old,
        new={**audit.snapshot(obj), "reason": body.reason},
    )
    db.commit()
    return obj


def delete_target(db: Session, ctx: RequestContext, p: Principal, target_id: int) -> None:
    obj = repo.get(db, target_id, lock=True)
    if obj is None:
        raise NotFound("Target definition not found")
    old = audit.snapshot(obj)
    with translate_db_errors():
        db.delete(obj)
        db.flush()  # trigger rejects non-DRAFT definitions
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="target.delete",
        entity_type="ml_target_definition",
        entity_id=target_id,
        old=old,
    )
    db.commit()


# ---- data quality (read-only; may run on an UNAPPROVED target for exploration, clearly labelled) ----------------
def data_quality(
    db: Session,
    p: Principal,
    *,
    pbs_id: int | None,
    target_definition_id: int,
    d_from: date,
    d_to: date,
    as_of: datetime | None,
    hour_convention: str | None,
    partial_policy: str,
) -> DataQualityResponse:
    p.scope.ensure_visible()
    effective = p.scope.restrict_pbs_id(pbs_id)
    if effective is None:
        raise Invalid(
            "pbs_id is required (one PBS per request keeps this synchronous query bounded)"
        )
    if pbs_repo.get_row(db, p.scope, effective) is None:
        raise NotFound("PBS not found")
    if d_to < d_from:
        raise Invalid("date_to must not be before date_from")
    if (d_to - d_from).days + 1 > MAX_QUALITY_DAYS:
        raise Invalid(f"At most {MAX_QUALITY_DAYS} days per request")
    now = datetime.now(UTC)
    as_of = (as_of if as_of is None or as_of.tzinfo else as_of.replace(tzinfo=UTC)) or now
    if as_of > now:
        raise Invalid("as_of cannot be in the future")
    if partial_policy not in ("drop", "keep"):
        raise Invalid("partial_policy must be 'drop' or 'keep'")

    target = get_target(db, target_definition_id)
    approved = target.status == TargetStatus.APPROVED.value
    if target.hour_convention is not None:
        if hour_convention and hour_convention != target.hour_convention:
            raise Invalid(
                "hour_convention cannot differ from the one recorded on the target definition"
            )
        used, source = target.hour_convention, "target"
    elif hour_convention:
        used, source = hour_convention, "request_override"
    else:
        raise Invalid(
            f"This target definition has no hour convention yet: pass hour_convention={DECIDED_HOUR_CONVENTION.value} "
            "to explore, or approve the definition with it"
        )
    try:
        check_hour_convention(
            used
        )  # U-1/U-2: an old HOUR_ENDING definition or override would reinterpret entry hours
        check_no_mixed_demand(
            target.spec
        )  # DEM-1: not even exploration mixes entered and derived demand
    except SpecError as exc:
        raise Invalid(str(exc)) from exc

    cfg = DatasetConfig(
        target_spec=target.spec,
        feeder_aggregation=target.feeder_aggregation,
        eligible_statuses=tuple(target.eligible_statuses),
        hour_convention=used,
        timezone=target.timezone,
        partial_policy=partial_policy,
    )
    ds = build_dataset(db, cfg, [effective], d_from, d_to, as_of)
    warnings = [
        "Feeder values are aggregated per the target definition's feeder_aggregation; whether that matches "
        "reality is part of the unconfirmed business definition.",
        "Assignments are reconstructed as known at as_of using created_at; later edits to an assignment's "
        "effective_to are not versioned and are not reconstructed.",
        "Summary heuristics (flat runs, gaps) are not anomaly detection and make no claim about correctness.",
    ]
    if not approved:
        warnings.insert(
            0,
            f"EXPERIMENTAL: target definition #{target.id} is {target.status}, not APPROVED. "
            "Nothing here is an official demand figure and it cannot be used for production training.",
        )
    return DataQualityResponse(
        target=TargetBrief(
            id=target.id, name=target.name, version=target.version, status=target.status
        ),
        official=approved,
        experimental=not approved,
        hour_convention_used=used,
        hour_convention_source=source,
        as_of=as_of,
        date_from=d_from,
        date_to=d_to,
        partial_policy=partial_policy,
        dataset_hash=ds.meta["dataset_hash"],
        rows=ds.meta["rows"],
        entries_considered=ds.meta["entries_considered"],
        pbs=quality.summarize(ds.frame, ds.coverage_changes),
        warnings=warnings,
    )
