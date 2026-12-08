from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.database import check_readiness, get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def liveness() -> dict[str, str]:
    """Process is up. Does not touch the database."""
    return {"status": "ok"}


@router.get("/health/ready")
def readiness(
    response: Response, db: Annotated[Session, Depends(get_db)]
) -> dict[str, object]:
    """DB reachable AND postgis + btree_gist installed; otherwise 503."""
    try:
        result = check_readiness(db)
    except Exception:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"database": False, "ready": False}
    if not result["ready"]:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result
