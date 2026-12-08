from typing import Annotated

from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.core.permissions import Principal
from app.dependencies import get_current_principal
from app.features.meta.logic import build_meta
from app.features.meta.schemas import MetaOut

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("", response_model=MetaOut)
def read_meta(
    _: Annotated[Principal, Depends(get_current_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, object]:
    """Policy flags for the UI. Any signed-in user may read them; nothing secret is included."""
    return build_meta(settings)
