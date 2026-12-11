"""Database access for the Zone and BREB forecasts. Scope is decided by zone_service; these functions only read."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.forecasting.models import TargetDefinition
from app.features.pbs.models import Pbs
from app.features.zones.models import Zone


@dataclass(frozen=True)
class ZonePbs:
    id: int
    code: str
    name: str
    is_active: bool


def get_zone(db: Session, zone_id: int) -> Zone | None:
    return db.get(Zone, zone_id)


def get_target(db: Session, target_id: int) -> TargetDefinition | None:
    return db.get(TargetDefinition, target_id)


def zone_pbs(db: Session, zone_id: int) -> list[ZonePbs]:
    """Every PBS of the Zone (pbs.zone_id is NOT NULL and a PBS never moves Zone), ordered by code."""
    rows = db.execute(
        select(Pbs.id, Pbs.code, Pbs.name, Pbs.is_active)
        .where(Pbs.zone_id == zone_id)
        .order_by(Pbs.code)
    ).all()
    return [ZonePbs(int(r.id), r.code, r.name, bool(r.is_active)) for r in rows]


def zones_with_pbs(db: Session) -> list[tuple[Zone, frozenset[int]]]:
    """Every Zone with the ids of all its PBS (active or not), ordered by code."""
    zones = list(db.scalars(select(Zone).order_by(Zone.code)))
    members: dict[int, set[int]] = {z.id: set() for z in zones}
    for pbs_id, zone_id in db.execute(select(Pbs.id, Pbs.zone_id)).all():
        members.setdefault(int(zone_id), set()).add(int(pbs_id))
    return [(z, frozenset(members[z.id])) for z in zones]
