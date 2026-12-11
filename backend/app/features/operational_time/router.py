from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.core.permissions import Perm, Principal
from app.dependencies import Db, require_permission
from app.features.operational_time import service
from app.features.operational_time.schemas import EffectiveOut

router = APIRouter(prefix="/operational-time", tags=["operational-time"])
Cfg = Annotated[Settings, Depends(get_settings)]
Reader = Annotated[Principal, Depends(require_permission(Perm.ENTRIES_READ))]


@router.get("/effective", response_model=EffectiveOut)
def effective(
    db: Db, p: Reader, settings: Cfg, pbs_id: int | None = None, on: date | None = None
) -> EffectiveOut:
    return service.effective(db, p, settings, pbs_id, on)
