"""Shared loading and response mapping for feeder-based aggregates (GF, revision 2). Every level (Grid, PBS, Zone, BREB) loads
its inputs through `load` and maps hours through `hour_out`, so the selection, attribution and counting rules exist ONCE."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import Conflict, NotFound
from app.features.forecasting import aggregation_repository as repo
from app.features.forecasting.aggregation import (
    HOUR,
    AggHour,
    FeederForecast,
    FeederRef,
    HourStatus,
    Member,
    aggregate,
    attribute,
    select_forecasts,
)
from app.features.forecasting.aggregation_schemas import (
    AggregateHourOut,
    AggregateSummary,
    ExcludedForecastOut,
    FeederOut,
    GroupHourOut,
    MissingFeederOut,
    SourceOut,
)
from app.features.forecasting.models import TargetDefinition
from app.features.forecasting.zone_schemas import TargetBrief
from app.features.pbs.models import Pbs
from app.shared.operational_time import OPERATIONAL_TIMEZONE

TZ = ZoneInfo(OPERATIONAL_TIMEZONE)
INTERVAL_NOTE = "No prediction interval is shown for a sum of feeder forecasts: feeder intervals cannot be added up into a valid interval."


def common_notes(level: str) -> list[str]:
    """The notes every feeder-based aggregate carries; `level` names it ("Zone", "Grid", "BREB") in the PARTIAL warning."""
    return [
        "Each feeder forecast is counted once, under the PBS the feeder was assigned to in that hour; a feeder without a PBS "
        "assignment in an hour counts in no total.",
        "PARTIAL: one or more expected feeder forecasts are missing, so the value is the sum of the available feeders only and "
        f"is NOT a {level} total. MISSING: there is no value; a missing forecast is never counted as zero.",
        "Every feeder contributes its latest forecast for the chosen target definition and lead time.",
        INTERVAL_NOTE,
        "Forecasts are only as meaningful as the target definition they were trained on; this is not an accuracy claim.",
    ]


COMMON_NOTES = common_notes("group")


@dataclass(frozen=True)
class Loaded:
    hours: list[datetime]
    feeders: list[FeederRef]
    attribution: dict[tuple[int, datetime], int]
    forecasts: dict[tuple[int, datetime], FeederForecast]


def aggregatable_target(db: Session, target_definition_id: int) -> TargetDefinition:
    target = db.get(TargetDefinition, target_definition_id)
    if target is None:
        raise NotFound("Target definition not found")
    if target.feeder_aggregation != "SUM":
        raise Conflict(
            f"Target definition aggregates feeders with {target.feeder_aggregation}; only SUM targets can be added up across feeders"
        )
    return target


def target_brief(t: TargetDefinition) -> TargetBrief:
    return TargetBrief(id=t.id, name=t.name, version=t.version, status=t.status)


def load(
    db: Session,
    feeders: Sequence[FeederRef],
    target_definition_id: int,
    hours: Sequence[datetime],
    *,
    horizon: int | None = None,
    origin: datetime | None = None,
) -> Loaded:
    hs = sorted(hours)
    if not hs or not feeders:
        return Loaded(hs, list(feeders), {}, {})
    ids = [f.id for f in feeders]
    d_from = hs[0].astimezone(TZ).date() - timedelta(days=1)
    d_to = hs[-1].astimezone(TZ).date() + timedelta(days=1)
    spans = repo.assignments(db, ids, d_from, d_to)
    day_start = repo.day_start_lookup(db, {s.pbs_id for s in spans})
    attribution = attribute(hs, feeders, spans, day_start)
    rows = repo.forecast_rows(
        db, ids, target_definition_id, hs[0], hs[-1] + HOUR, horizon=horizon, origin=origin
    )
    wanted = set(hs)
    forecasts = select_forecasts(r for r in rows if r.target_ts in wanted)
    return Loaded(hs, list(feeders), attribution, forecasts)


def run(
    loaded: Loaded, member: Member, static_member: Callable[[FeederRef], bool] | None = None
) -> list[AggHour]:
    return aggregate(
        loaded.hours, loaded.feeders, loaded.attribution, loaded.forecasts, member, static_member
    )


def pbs_codes(db: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {
        int(i): c
        for i, c in db.execute(select(Pbs.id, Pbs.code).where(Pbs.id.in_(sorted(ids)))).all()
    }


def codes_for(results: Sequence[AggHour]) -> set[int]:
    out: set[int] = set()
    for h in results:
        out |= {p for _, p in h.expected}
    return out


def hour_out(
    h: AggHour,
    codes: Mapping[int, str],
    feeder_codes: Mapping[int, str],
    breakdown: Sequence[GroupHourOut] = (),
) -> AggregateHourOut:
    return AggregateHourOut(
        hour_start_at=h.hour_start_at,
        local_hour=h.hour_start_at.astimezone(TZ).hour,
        status=h.status.value,
        forecast_mw=h.forecast_mw,
        available_feeder_count=h.available_feeder_count,
        total_feeder_count=h.total_feeder_count,
        missing_feeders=[
            MissingFeederOut(
                feeder_id=f.id,
                feeder_code=f.code,
                pbs_id=p,
                pbs_code=codes.get(p, str(p)),
                is_active=f.is_active,
            )
            for f, p in h.missing
        ],
        sources=[
            SourceOut(
                forecast_id=s.forecast.forecast_id,
                feeder_id=s.feeder.id,
                feeder_code=s.feeder.code,
                grid_id=s.feeder.grid_id,
                pbs_id=s.pbs_id,
                pbs_code=codes.get(s.pbs_id, str(s.pbs_id)),
                predicted_mw=s.forecast.predicted_mw,
                model_version_id=s.forecast.model_version_id,
                horizon_hours=s.forecast.horizon_hours,
                forecast_origin=s.forecast.forecast_origin,
                generated_at=s.forecast.generated_at,
                data_quality_status=s.forecast.data_quality_status,
            )
            for s in h.sources
        ],
        excluded_unassigned=[
            ExcludedForecastOut(
                forecast_id=fc.forecast_id,
                feeder_id=fc.feeder_id,
                feeder_code=feeder_codes.get(fc.feeder_id, str(fc.feeder_id)),
                predicted_mw=fc.predicted_mw,
                model_version_id=fc.model_version_id,
            )
            for fc in h.excluded_unassigned
        ],
        breakdown=list(breakdown),
    )


def group_out(kind: Literal["PBS", "ZONE"], gid: int, code: str, h: AggHour) -> GroupHourOut:
    return GroupHourOut(
        kind=kind,
        id=gid,
        code=code,
        status=h.status.value,
        forecast_mw=h.forecast_mw,
        available_feeder_count=h.available_feeder_count,
        total_feeder_count=h.total_feeder_count,
    )


def summary(results: Sequence[AggHour]) -> AggregateSummary:
    n = {s: sum(1 for h in results if h.status is s) for s in HourStatus}
    return AggregateSummary(
        complete_hours=n[HourStatus.COMPLETE],
        partial_hours=n[HourStatus.PARTIAL],
        missing_hours=n[HourStatus.MISSING],
    )


def newest(results: Sequence[AggHour]) -> datetime | None:
    return max((s.forecast.generated_at for h in results for s in h.sources), default=None)


def feeders_out(feeders: Sequence[FeederRef]) -> list[FeederOut]:
    return [
        FeederOut(id=f.id, code=f.code, name=f.name, is_active=f.is_active, grid_id=f.grid_id)
        for f in feeders
    ]
