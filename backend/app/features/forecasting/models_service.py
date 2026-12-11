"""List/read models and training runs (scope-checked) and map them to API schemas."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Principal
from app.features.forecasting import registry_service as reg
from app.features.forecasting.api_schemas import ModelDetail, ModelOut, TrainingRunOut
from app.features.forecasting.models import ModelVersion, TrainingRun
from app.ml.summary import summarize_evaluation
from app.shared.pagination import PageParams, paginate

_COMMON = (
    "id",
    "target_definition_id",
    "pbs_id",
    "feeder_id",
    "training_run_id",
    "algorithm",
    "status",
    "dataset_hash",
    "data_cutoff",
    "acceptance",
    "supersedes_id",
    "promoted_by",
    "promoted_at",
    "archived_at",
    "archive_reason",
    "created_at",
)


def model_out(mv: ModelVersion) -> ModelOut:
    return ModelOut(
        **{k: getattr(mv, k) for k in _COMMON},
        evaluation_summary=summarize_evaluation(mv.evaluation),
    )


def model_detail(mv: ModelVersion) -> ModelDetail:
    return ModelDetail(
        **{k: getattr(mv, k) for k in _COMMON},
        evaluation_summary=summarize_evaluation(mv.evaluation),
        evaluation=mv.evaluation,
        feature_spec=mv.feature_spec,
        hyperparameters=mv.hyperparameters,
    )


def run_out(db: Session, run: TrainingRun) -> TrainingRunOut:
    mid = db.scalar(select(ModelVersion.id).where(ModelVersion.training_run_id == run.id))
    return TrainingRunOut(
        id=run.id,
        target_definition_id=run.target_definition_id,
        pbs_id=run.pbs_id,
        feeder_id=run.feeder_id,
        status=run.status,
        requested_by=run.requested_by,
        job_id=run.job_id,
        date_from=run.date_from,
        date_to=run.date_to,
        model_name=run.model_name,
        data_cutoff=run.data_cutoff,
        dataset_hash=run.dataset_hash,
        dataset_policy=run.dataset_policy,
        metrics=run.metrics,
        error=run.error,
        model_version_id=mid,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def list_models(
    db: Session,
    p: Principal,
    params: PageParams,
    *,
    pbs_id: int | None,
    status: str | None,
    target_definition_id: int | None,
) -> tuple[list[ModelOut], int]:
    p.scope.ensure_visible()
    ids = p.scope.pbs_filter(
        pbs_id
    )  # a client filter can never widen the scope; none = every readable PBS
    stmt = select(ModelVersion).order_by(ModelVersion.id.desc())
    if ids is not None:
        stmt = stmt.where(ModelVersion.pbs_id.in_(ids))
    if status:
        stmt = stmt.where(ModelVersion.status == status.upper())
    if target_definition_id is not None:
        stmt = stmt.where(ModelVersion.target_definition_id == target_definition_id)
    rows, total = paginate(db, stmt, params)
    return [model_out(r[0]) for r in rows], total


def list_runs(
    db: Session, p: Principal, params: PageParams, *, pbs_id: int | None, status: str | None
) -> tuple[list[TrainingRunOut], int]:
    p.scope.ensure_visible()
    ids = p.scope.pbs_filter(pbs_id)
    stmt = select(TrainingRun).order_by(TrainingRun.id.desc())
    if ids is not None:
        stmt = stmt.where(TrainingRun.pbs_id.in_(ids))
    if status:
        stmt = stmt.where(TrainingRun.status == status.upper())
    rows, total = paginate(db, stmt, params)
    return [run_out(db, r[0]) for r in rows], total


def get_run_out(db: Session, p: Principal, run_id: int) -> TrainingRunOut:
    return run_out(db, reg.get_run(db, p, run_id))


def get_model_detail(db: Session, p: Principal, model_id: int) -> ModelDetail:
    return model_detail(reg.get_model(db, p, model_id))
