"""U-8: the global FLAT_RUN threshold. Every route needs anomalies:configure; the service ALSO requires the SUPER_ADMIN role.
The threshold is global: no PBS, feeder or measure is accepted anywhere in this API."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, require_permission
from app.features.anomalies import service_flat_run as service
from app.features.anomalies.schemas import FlatRunOverview, FlatRunVersionCreate, FlatRunVersionOut

router = APIRouter(prefix="/anomaly-settings", tags=["anomalies"])
Configurer = Annotated[Principal, Depends(require_permission(Perm.ANOMALIES_CONFIGURE))]


@router.get("/flat-run", response_model=FlatRunOverview)
def get_flat_run_threshold(db: Db, p: Configurer) -> FlatRunOverview:
    return service.overview(db, p)


@router.post(
    "/flat-run/versions", response_model=FlatRunVersionOut, status_code=status.HTTP_201_CREATED
)
def create_flat_run_version(
    body: FlatRunVersionCreate, db: Db, ctx: Ctx, p: Configurer
) -> FlatRunVersionOut:
    return service.create_version(db, ctx, p, body)


@router.delete("/flat-run/versions/{version_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_flat_run_version(version_id: int, db: Db, ctx: Ctx, p: Configurer) -> Response:
    service.cancel_version(db, ctx, p, version_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
