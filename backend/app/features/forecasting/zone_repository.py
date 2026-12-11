"""Database access for the Zone forecast. Scope is decided by zone_service; these functions only read."""

from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.forecasting.models import PowerForecast, TargetDefinition
from app.features.forecasting.zone_logic import PbsHourForecast, ZonePbs
from app.features.pbs.models import Pbs
from app.features.zones.models import Zone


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


def hour_forecasts(
    db: Session,
    pbs_ids: Iterable[int],
    target_definition_id: int,
    horizon_hours: int,
    start: datetime,
    end: datetime,
) -> dict[tuple[int, datetime], PbsHourForecast]:
    """At most ONE forecast per (PBS, hour start in [start, end)): the given target and horizon only (ZF-2, one common basis),
    and when successive model versions forecast the same hour at that horizon, the most recently generated one (then the
    highest model version id) so no PBS is ever counted twice."""
    ids = sorted(set(pbs_ids))
    if not ids:
        return {}
    pf = PowerForecast
    rows = db.execute(
        select(pf.pbs_id, pf.target_ts, pf.predicted_mw, pf.model_version_id, pf.generated_at)
        .where(
            pf.pbs_id.in_(ids),
            pf.target_definition_id == target_definition_id,
            pf.horizon_hours == horizon_hours,
            pf.target_ts >= start,
            pf.target_ts < end,
        )
        .distinct(pf.pbs_id, pf.target_ts)
        .order_by(pf.pbs_id, pf.target_ts, pf.generated_at.desc(), pf.model_version_id.desc())
    ).all()
    return {
        (int(r.pbs_id), r.target_ts): PbsHourForecast(
            int(r.pbs_id), r.predicted_mw, int(r.model_version_id), r.generated_at
        )
        for r in rows
    }
