from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.config import Settings, get_settings
from app.core.permissions import Perm, Principal
from app.dependencies import Ctx, Db, get_current_principal, require_permission
from app.features.data_entry import service
from app.features.data_entry.schemas import (
    BulkRequest,
    BulkResponse,
    EntryCreate,
    EntryOut,
    EntrySummaryOut,
    EntryUpdate,
    RevisionOut,
    TransitionRequest,
)
from app.features.data_entry.workflow import Status
from app.shared.pagination import Page, Pagination

router = APIRouter(prefix="/entries", tags=["entries"])
Cfg = Annotated[Settings, Depends(get_settings)]
Reader = Annotated[Principal, Depends(require_permission(Perm.ENTRIES_READ))]
Writer = Annotated[Principal, Depends(require_permission(Perm.ENTRIES_WRITE))]
Actor = Annotated[
    Principal, Depends(get_current_principal)
]  # per-action permission checked in the service
Hour = Annotated[int | None, Query(ge=0, le=23)]


@router.get("", response_model=Page[EntryOut])
def list_entries(
    db: Db,
    p: Reader,
    params: Pagination,
    settings: Cfg,
    pbs_id: int | None = None,
    feeder_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status_filter: Annotated[Status | None, Query(alias="status")] = None,
    grid_id: int | None = None,
    zone_id: int | None = None,
    hour_from: Hour = None,
    hour_to: Hour = None,
) -> Page[EntryOut]:
    items, total = service.list_entries(
        db,
        p,
        params,
        timezone=settings.business_timezone,
        hour_from=hour_from,
        hour_to=hour_to,
        pbs_id=pbs_id,
        feeder_id=feeder_id,
        date_from=date_from,
        date_to=date_to,
        status=status_filter,
        grid_id=grid_id,
        zone_id=zone_id,
    )
    return Page(
        items=[EntryOut.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/summary", response_model=EntrySummaryOut)
def entry_summary(
    db: Db,
    p: Reader,
    settings: Cfg,
    zone_id: int | None = None,
    pbs_id: int | None = None,
    grid_id: int | None = None,
    feeder_id: int | None = None,
    on: date | None = None,
    hour_from: Hour = None,
    hour_to: Hour = None,
) -> EntrySummaryOut:
    """Read-only counts for the hourly entry screen (HE-1). An ALL-scope account must name one Zone; hours are Asia/Dhaka
    clock hours (one bound alone = that hour; from > to wraps past midnight)."""
    return service.entry_summary(
        db,
        p,
        settings,
        zone_id=zone_id,
        pbs_id=pbs_id,
        grid_id=grid_id,
        feeder_id=feeder_id,
        on=on,
        hour_from=hour_from,
        hour_to=hour_to,
    )


@router.post("", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
def create_entry(body: EntryCreate, db: Db, ctx: Ctx, p: Writer, settings: Cfg) -> EntryOut:
    return EntryOut.model_validate(service.create_entry(db, ctx, p, settings, body))


@router.put("/bulk", response_model=BulkResponse)
def bulk_upsert(body: BulkRequest, db: Db, ctx: Ctx, p: Writer, settings: Cfg) -> BulkResponse:
    return service.bulk_upsert(db, ctx, p, settings, body)


@router.get("/{entry_id}", response_model=EntryOut)
def get_entry(entry_id: int, db: Db, p: Reader) -> EntryOut:
    return EntryOut.model_validate(service.get_entry(db, p, entry_id))


@router.patch("/{entry_id}", response_model=EntryOut)
def update_entry(
    entry_id: int, body: EntryUpdate, db: Db, ctx: Ctx, p: Writer, settings: Cfg
) -> EntryOut:
    return EntryOut.model_validate(service.update_entry(db, ctx, p, settings, entry_id, body))


@router.post("/{entry_id}/transitions", response_model=EntryOut)
def transition(
    entry_id: int, body: TransitionRequest, db: Db, ctx: Ctx, p: Actor, settings: Cfg
) -> EntryOut:
    return EntryOut.model_validate(service.transition(db, ctx, p, settings, entry_id, body))


@router.get("/{entry_id}/revisions", response_model=list[RevisionOut])
def revisions(entry_id: int, db: Db, p: Reader) -> list[RevisionOut]:
    return [RevisionOut.model_validate(r) for r in service.entry_revisions(db, p, entry_id)]
