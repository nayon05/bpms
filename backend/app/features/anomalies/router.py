from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.config import Settings, get_settings
from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, require_permission
from app.features.anomalies import service
from app.features.anomalies.schemas import (
    AnomalyMeasure,
    AnomalyOut,
    AnomalyRule,
    AnomalyStatus,
    ReviewRequest,
)
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/anomalies", tags=["anomalies"])
Cfg = Annotated[Settings, Depends(get_settings)]
Reader = Annotated[Principal, Depends(require_permission(Perm.REPORTS_READ))]
Reviewer = Annotated[Principal, Depends(require_permission(Perm.ANOMALIES_REVIEW))]


@router.get("", response_model=Page[AnomalyOut])
def list_anomalies(
    db: Db,
    p: Reader,
    params: Pagination,
    cfg: Cfg,
    pbs_id: int | None = None,
    feeder_id: int | None = None,
    status_filter: Annotated[AnomalyStatus | None, Query(alias="status")] = None,
    rule: AnomalyRule | None = None,
    measure: AnomalyMeasure | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[AnomalyOut]:
    """Newest first. Flags are statistical prompts for review, not proof that a value is wrong."""
    items, total = service.list_anomalies(
        db,
        p,
        params,
        cfg.business_timezone,
        pbs_id=pbs_id,
        feeder_id=feeder_id,
        status=status_filter,
        rule=rule,
        measure=measure,
        date_from=date_from,
        date_to=date_to,
    )
    return Page(
        items=[AnomalyOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/{anomaly_id}", response_model=AnomalyOut)
def get_anomaly(anomaly_id: int, db: Db, p: Reader) -> AnomalyOut:
    return AnomalyOut.model_validate(service.get_anomaly(db, p, anomaly_id))


@router.post("/{anomaly_id}/review", response_model=AnomalyOut)
def review_anomaly(
    anomaly_id: int, body: ReviewRequest, db: Db, ctx: Ctx, p: Reviewer
) -> AnomalyOut:
    """Dismiss or confirm an OPEN flag with a note. A decision is final (409 if already reviewed)."""
    return AnomalyOut.model_validate(service.review_anomaly(db, ctx, p, anomaly_id, body))
