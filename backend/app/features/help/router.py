from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.permissions import Principal
from app.dependencies import get_current_principal
from app.features.help import service
from app.features.help.schemas import ManualOut

router = APIRouter(prefix="/help", tags=["help"])


@router.get("/manual", response_model=ManualOut)
def read_manual(
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> dict[str, object]:
    """The signed-in user's OWN user manual. No parameters: the server chooses it from the account's role in the database and
    removes the sections for permissions the account does not hold."""
    manual, reason = service.manual_for(principal)
    if manual is None:
        return {"manual": None, "reason": reason}
    body = asdict(manual)
    for s in body["sections"]:
        s.pop(
            "requires", None
        )  # internal: which permission shows a section is not part of the response
    return {"manual": body, "reason": None}
