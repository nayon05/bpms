"""Training requests and the model registry (promotion / rollback / rejection). Permission-checked in the service
so the Phase 10 routers can stay thin. Promotion never happens automatically."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.context import RequestContext
from app.core.exceptions import Conflict, Invalid, NotFound
from app.core.permissions import Perm, Principal
from app.features.audit import service as audit
from app.features.forecasting.models import ModelVersion, TargetDefinition, TrainingRun
from app.features.pbs.models import Pbs
from app.jobs import queue
from app.jobs.states import ArtifactIntegrityError, JobType
from app.ml.acceptance import AcceptanceCriteria, evaluate_acceptance
from app.ml.artifacts import verify_artifact
from app.ml.gate import assert_trainable, require_trainable
from app.ml.models import MODEL_NAMES
from app.ml.registry_states import ModelStatus
from app.ml.tasks import ALLOWED_EVAL_OVERRIDES
from app.shared.db import translate_db_errors
from app.shared.limits import MAX_TRAIN_WINDOW_DAYS
from app.shared.timezone import business_today

_EVIDENCE = {"evaluation", "feature_spec", "hyperparameters"}


def request_training(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    settings: Settings,
    *,
    target_definition_id: int,
    pbs_id: int,
    date_from: date | None = None,
    date_to: date | None = None,
    model_name: str = "hist_gbr",
    eval_overrides: dict[str, Any] | None = None,
) -> TrainingRun:
    """Queue a training run (HTTP 202 in Phase 10). The approval gate is checked here AND again in the worker."""
    p.require(Perm.FORECAST_TRAIN)
    target = db.get(TargetDefinition, target_definition_id)
    if target is None:
        raise NotFound("Target definition not found")
    assert_trainable(target)
    if db.get(Pbs, pbs_id) is None:
        raise NotFound("PBS not found")
    if model_name not in MODEL_NAMES:
        raise Invalid(f"model_name must be one of {', '.join(MODEL_NAMES)}")
    overrides = eval_overrides or {}
    if set(overrides) - ALLOWED_EVAL_OVERRIDES:
        raise Invalid(
            f"Unknown evaluation override(s): {', '.join(sorted(set(overrides) - ALLOWED_EVAL_OVERRIDES))}"
        )
    today = business_today(target.timezone)
    d_to = date_to or today - timedelta(days=1)
    d_from = date_from or d_to - timedelta(days=settings.training_default_window_days - 1)
    if d_to < d_from or d_to > today:
        raise Invalid("Invalid training window")
    if (d_to - d_from).days + 1 > MAX_TRAIN_WINDOW_DAYS:
        raise Invalid(f"Training window is limited to {MAX_TRAIN_WINDOW_DAYS} days")
    run = TrainingRun(
        target_definition_id=target.id,
        pbs_id=pbs_id,
        requested_by=p.user_id,
        date_from=d_from,
        date_to=d_to,
        model_name=model_name,
        config={"eval_overrides": overrides},
    )
    with translate_db_errors():
        db.add(run)
        db.flush()  # partial unique index: only one open run per (target, pbs)
    run.job_id, _ = queue.enqueue(db, JobType.TRAIN, {"run_id": run.id}, created_by=p.user_id)
    db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="model.train_requested",
        entity_type="ml_training_run",
        entity_id=run.id,
        new={
            "target_definition_id": target.id,
            "pbs_id": pbs_id,
            "model_name": model_name,
            "date_from": d_from,
            "date_to": d_to,
            "job_id": run.job_id,
        },
    )
    db.commit()
    return run


def get_run(db: Session, p: Principal, run_id: int) -> TrainingRun:
    p.scope.ensure_visible()
    run = db.get(TrainingRun, run_id)
    if run is None or not p.scope.can_access_pbs(run.pbs_id):
        raise NotFound("Training run not found")
    return run


def get_model(db: Session, p: Principal, model_id: int) -> ModelVersion:
    p.scope.ensure_visible()
    mv = db.get(ModelVersion, model_id)
    if mv is None or not p.scope.can_access_pbs(mv.pbs_id):
        raise NotFound("Model version not found")
    return mv


def _lock_model(db: Session, model_id: int) -> ModelVersion:
    mv = db.get(ModelVersion, model_id, with_for_update=True)
    if mv is None:
        raise NotFound("Model version not found")
    return mv


def _verify(settings: Settings, mv: ModelVersion) -> None:
    try:
        verify_artifact(Path(settings.artifact_dir), mv.artifact_path, mv.artifact_sha256)
    except ArtifactIntegrityError as exc:
        raise Conflict(f"Model artifact failed verification: {exc}") from exc


def _approved_target(db: Session, mv: ModelVersion) -> TargetDefinition:
    # a RETIRED/unapproved definition blocks promotion and rollback (Conflict)
    return require_trainable(db.get(TargetDefinition, mv.target_definition_id))


def promote_model(
    db: Session,
    ctx: RequestContext,
    p: Principal,
    settings: Settings,
    model_id: int,
    criteria: AcceptanceCriteria,
) -> ModelVersion:
    """CANDIDATE -> ACTIVE. Requires an approved target, a verified artifact and acceptance criteria that PASS
    against the stored evaluation. The previous ACTIVE version (if any) is archived in the same transaction."""
    p.require(Perm.FORECAST_PROMOTE)
    mv = _lock_model(db, model_id)
    if mv.status != ModelStatus.CANDIDATE.value:
        raise Conflict(f"Only CANDIDATE models can be promoted (this one is {mv.status})")
    _approved_target(db, mv)
    _verify(settings, mv)
    result = evaluate_acceptance(mv.evaluation, criteria)
    if not result["passed"]:
        failed = "; ".join(
            f"{c['check']} (observed {c['observed']}, required {c['required']})"
            for c in result["checks"]
            if not c["passed"]
        )
        raise Conflict(f"Acceptance criteria not met: {failed}")
    current = db.scalars(
        select(ModelVersion)
        .where(
            ModelVersion.target_definition_id == mv.target_definition_id,
            ModelVersion.pbs_id == mv.pbs_id,
            ModelVersion.status == ModelStatus.ACTIVE.value,
        )
        .with_for_update()
    ).first()
    now = datetime.now(UTC)
    with translate_db_errors():
        if current is not None:
            current.status, current.archived_at, current.archive_reason = (
                ModelStatus.ARCHIVED.value,
                now,
                "SUPERSEDED",
            )
            db.flush()  # must precede the activation: the unique ACTIVE index is checked per statement
        mv.status, mv.promoted_by, mv.promoted_at = ModelStatus.ACTIVE.value, p.user_id, now
        mv.acceptance, mv.supersedes_id = result, current.id if current else None
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="model.promote",
        entity_type="ml_model_version",
        entity_id=mv.id,
        old={"status": "CANDIDATE"},
        new={
            **audit.snapshot(mv, _EVIDENCE),
            "superseded": current.id if current else None,
            "criteria": result["criteria"],
        },
    )
    db.commit()
    return mv


def rollback_model(
    db: Session, ctx: RequestContext, p: Principal, settings: Settings, model_id: int
) -> ModelVersion:
    """Roll back FROM the ACTIVE model to the version it superseded. Returns the restored (now ACTIVE) version."""
    p.require(Perm.FORECAST_PROMOTE)
    current = _lock_model(db, model_id)
    if current.status != ModelStatus.ACTIVE.value:
        raise Conflict(f"Only the ACTIVE model can be rolled back (this one is {current.status})")
    if current.supersedes_id is None:
        raise Conflict("There is no previous version to roll back to")
    prev = _lock_model(db, current.supersedes_id)
    if prev.status != ModelStatus.ARCHIVED.value:
        raise Conflict(f"The previous version is {prev.status} and cannot be restored")
    _approved_target(db, current)
    _verify(settings, prev)
    now = datetime.now(UTC)
    with translate_db_errors():
        current.status, current.archived_at, current.archive_reason = (
            ModelStatus.ARCHIVED.value,
            now,
            "ROLLED_BACK",
        )
        db.flush()
        prev.status, prev.archived_at, prev.archive_reason = ModelStatus.ACTIVE.value, None, None
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="model.rollback",
        entity_type="ml_model_version",
        entity_id=current.id,
        old={"active": current.id},
        new={"active": prev.id, "rolled_back_from": current.id},
    )
    db.commit()
    return prev


def reject_model(
    db: Session, ctx: RequestContext, p: Principal, model_id: int, reason: str
) -> ModelVersion:
    p.require(Perm.FORECAST_PROMOTE)
    mv = _lock_model(db, model_id)
    if mv.status != ModelStatus.CANDIDATE.value:
        raise Conflict(f"Only CANDIDATE models can be rejected (this one is {mv.status})")
    if len(reason.strip()) < 5:
        raise Invalid("A reason of at least 5 characters is required")
    mv.status, mv.archived_at, mv.archive_reason = (
        ModelStatus.REJECTED.value,
        datetime.now(UTC),
        reason.strip()[:200],
    )
    with translate_db_errors():
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="model.reject",
        entity_type="ml_model_version",
        entity_id=mv.id,
        new={"status": "REJECTED", "reason": reason},
    )
    db.commit()
    return mv
