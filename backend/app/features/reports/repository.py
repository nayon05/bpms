from collections.abc import Collection
from datetime import date
from typing import Any

from sqlalchemy import Select, and_, bindparam, case, column, func, literal_column, select, text
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session
from sqlalchemy.types import BigInteger, Date

from app.core.permissions import Scope, ScopeKind
from app.features.feeders.models import Feeder
from app.features.grids.models import Grid
from app.features.pbs.models import Pbs
from app.features.reports.logic import LATE_REASONS_SHOWN, PlaceFilter
from app.features.zones.models import Zone
from app.shared.operational_time import OPERATIONAL_TIMEZONE

MEASURES = ("received", "local", "loadshed", "demand", "loss")


# REP-2 place filters, written once for every report query. `{t}` is the alias of a row carrying feeder_id and pbs_id (an entry
# or a feeder assignment). Zone = the zone of the PBS the row is attributed to (a PBS never changes Zone); Grid = the feeder's
# grid. Every value is bound; the scope is applied separately (pbs_ids) and these clauses can only narrow it.
def _place_sql(t: str) -> str:
    return f"""
      AND (CAST(:feeder_id AS bigint) IS NULL OR {t}.feeder_id = CAST(:feeder_id AS bigint))
      AND (CAST(:grid_id AS bigint) IS NULL
           OR {t}.feeder_id IN (SELECT pf.id FROM feeders pf WHERE pf.grid_id = CAST(:grid_id AS bigint)))
      AND (CAST(:zone_id AS bigint) IS NULL
           OR {t}.pbs_id IN (SELECT pp.id FROM pbs pp WHERE pp.zone_id = CAST(:zone_id AS bigint)))"""  # noqa: S608 - `t` is a fixed alias


# REP-2 R-1b hour window: the Asia/Dhaka clock hour of the period START (`{start}` is a timestamptz expression).
def _hour_sql(start: str) -> str:
    return f"""(CAST(:hours AS integer[]) IS NULL
           OR CAST(extract(hour FROM {start} AT TIME ZONE :tz) AS integer) = ANY(CAST(:hours AS integer[])))"""


def _place_params(place: PlaceFilter | None) -> dict[str, Any]:
    if place is None:
        return {"zone_id": None, "grid_id": None, "feeder_id": None, "hours": None}
    return {
        "zone_id": place.zone_id,
        "grid_id": place.grid_id,
        "feeder_id": place.feeder_id,
        "hours": None if place.hours is None else sorted(place.hours),
    }


def scoped_pbs_ids(scope: Scope, requested: frozenset[int] | None) -> frozenset[int] | None:
    """The PBS a query may include: the requested set, never wider than the scope (None = every PBS, ALL scope only)."""
    if scope.kind is ScopeKind.ALL:
        return requested
    readable = scope.readable_pbs_ids
    return readable if requested is None else readable & requested


# ---- the feeder-hour layer (Task 10, GATE-1/GATE-2): the ONE place that turns entries into hourly values -----------------
# A report hour is an Asia/Dhaka clock hour [H:00, H+1:00) of the period START instant (never the label, never the operational
# date). Every allowed grid (15/30/60-minute periods, day start a multiple of the period) fits inside clock hours. A feeder's
# value for an hour is the MEAN of its periods in that hour (MW are instantaneous, U-6), and only when every period of the hour
# is present (`complete`); otherwise the feeder-hour is missing and never partially filled (GATE-2). On the 00:00/60-minute grid
# a feeder-hour is exactly one entry, so the values are the entry's own (sum of one row: no rounding, unchanged reports).
# The range is the Asia/Dhaka calendar date of the hour; the operational date of such an hour is that date or the day before.
# `demand` is ENTERED demand only (DEM-1b): a DERIVED row has none, so an hour with any derived entry shows no entered demand;
# new data is covered by the official demand, computed from the four components.
FEEDER_HOURS_SQL = (
    """
SELECT g.assignment_id, g.feeder_id, g.pbs_id, CAST(g.hour_local AS date) AS local_date,
       CAST(extract(hour FROM g.hour_local) AS integer) AS local_hour, g.hour_local AT TIME ZONE :tz AS hour_start_at,
       g.entries, g.incomplete, g.complete,
       CASE WHEN g.complete AND g.n_received = g.entries THEN g.received END AS received,
       CASE WHEN g.complete AND g.n_local = g.entries THEN g.local END AS local,
       CASE WHEN g.complete AND g.n_loadshed = g.entries THEN g.loadshed END AS loadshed,
       CASE WHEN g.complete AND g.n_demand = g.entries THEN g.demand END AS demand,
       CASE WHEN g.complete AND g.n_loss = g.entries THEN g.loss END AS loss
FROM (
  SELECT x.assignment_id, x.feeder_id, x.pbs_id, x.hour_local, count(*) AS entries,
         count(*) FILTER (WHERE x.incomplete) AS incomplete,
         (min(x.minutes) = max(x.minutes) AND count(*) * max(x.minutes) = 60) AS complete,
         count(x.received_from_grid_mw) AS n_received, CASE WHEN count(*) = 1 THEN sum(x.received_from_grid_mw) ELSE avg(x.received_from_grid_mw) END AS received,
         count(x.local_generation_mw) AS n_local, CASE WHEN count(*) = 1 THEN sum(x.local_generation_mw) ELSE avg(x.local_generation_mw) END AS local,
         count(x.loadshed_mw) AS n_loadshed, CASE WHEN count(*) = 1 THEN sum(x.loadshed_mw) ELSE avg(x.loadshed_mw) END AS loadshed,
         count(x.entered_demand_mw) AS n_demand, CASE WHEN count(*) = 1 THEN sum(x.entered_demand_mw) ELSE avg(x.entered_demand_mw) END AS demand,
         count(x.loss_mw) AS n_loss, CASE WHEN count(*) = 1 THEN sum(x.loss_mw) ELSE avg(x.loss_mw) END AS loss
  FROM (
    SELECT e.*, date_trunc('hour', e.period_start_at AT TIME ZONE :tz) AS hour_local,
           CASE WHEN e.demand_source = 'ENTERED' THEN e.demand_mw END AS entered_demand_mw,
           extract(epoch FROM e.period_end_at - e.period_start_at) / 60 AS minutes,
           (e.received_from_grid_mw IS NULL OR e.local_generation_mw IS NULL OR e.loadshed_mw IS NULL
            OR e.loss_mw IS NULL) AS incomplete
    FROM hourly_power_entries e
    WHERE e.status IN :statuses
      AND e.entry_date >= CAST(:d_from AS date) - 1 AND e.entry_date <= CAST(:d_to AS date)
      AND (CAST(:pbs_ids AS bigint[]) IS NULL OR e.pbs_id = ANY(CAST(:pbs_ids AS bigint[])))"""  # noqa: S608 - fixed whitelists only; every value is bound
    + _place_sql("e")
    + """
  ) x
  WHERE CAST(x.hour_local AS date) BETWEEN CAST(:d_from AS date) AND CAST(:d_to AS date)
    AND (CAST(:hours AS integer[]) IS NULL OR CAST(extract(hour FROM x.hour_local) AS integer) = ANY(CAST(:hours AS integer[])))
  GROUP BY x.assignment_id, x.feeder_id, x.pbs_id, x.hour_local
) g"""
)
_FEEDER_HOUR_MEASURES = ("received", "local", "loadshed", "demand", "loss")


def feeder_hours(
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    pbs_ids: Collection[int] | None,
    place: PlaceFilter | None = None,
) -> Any:
    """The feeder-hour rows (see FEEDER_HOURS_SQL) as a subquery with its values bound."""
    stmt = text(FEEDER_HOURS_SQL).bindparams(
        bindparam("statuses", value=list(statuses), expanding=True),
        bindparam("d_from", value=d_from),
        bindparam("d_to", value=d_to),
        bindparam("pbs_ids", value=_ids(pbs_ids)),
        bindparam("tz", value=OPERATIONAL_TIMEZONE),
        *(
            bindparam(k, value=v) if k == "hours" else bindparam(k, value=v, type_=BigInteger)
            for k, v in _place_params(place).items()
        ),
    )
    cols: list[Any] = [
        column(n)
        for n in (
            "assignment_id",
            "feeder_id",
            "pbs_id",
            "local_date",
            "local_hour",
            "hour_start_at",
            "entries",
            "incomplete",
            "complete",
            *_FEEDER_HOUR_MEASURES,
        )
    ]
    return stmt.columns(*cols).subquery("fh")


def _entity(entity: str, fh: Any):  # type: ignore[no-untyped-def]
    if entity == "pbs":
        return Pbs, [(Pbs, Pbs.id == fh.c.pbs_id)]
    if (
        entity == "grid"
    ):  # grid comes from the FEEDER; a grid is never attached to a zone or PBS directly
        return Grid, [(Feeder, Feeder.id == fh.c.feeder_id), (Grid, Grid.id == Feeder.grid_id)]
    if (
        entity == "feeder"
    ):  # REP-2: the feeder itself; its hours are those attributed to a readable PBS
        return Feeder, [(Feeder, Feeder.id == fh.c.feeder_id)]
    # zone: the entry's PBS (= assignment effective when measured) -> that PBS's zone
    return Zone, [(Pbs, Pbs.id == fh.c.pbs_id), (Zone, Zone.id == Pbs.zone_id)]


def hourly_query(
    entity: str,
    scope: Scope,
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    place: PlaceFilter,
) -> Select:  # type: ignore[type-arg]
    # a PBS user's totals: readable PBS only (D-04); the place filters narrow the feeder-hours, whatever the grouping
    pbs_ids = scoped_pbs_ids(scope, place.pbs_ids)
    fh = feeder_hours(statuses, d_from, d_to, pbs_ids, place)
    tbl, joins = _entity(entity, fh)
    complete = fh.c.complete.is_(True)
    incomplete = func.coalesce(func.sum(fh.c.incomplete).filter(complete), 0)
    feeders = func.count().filter(complete)
    stmt = select(
        tbl.id.label("entity_id"),
        tbl.code.label("entity_code"),
        tbl.name.label("entity_name"),
        fh.c.local_date.label("entry_date"),
        fh.c.local_hour.label("entry_hour"),
        fh.c.hour_start_at,
        *(func.sum(fh.c[k]).label(k) for k in MEASURES),
        feeders.label("feeders"),
        func.coalesce(func.sum(fh.c.entries).filter(complete), 0).label("entries"),
        incomplete.label("incomplete"),
        func.count().filter(~complete).label("partial"),
        # Official demand (approved formula, CLAUDE.md section 6): only when EVERY entry used for the hour has all four
        # components; one missing component makes the hour's official demand unknown (NULL), never computed with a zero.
        case(
            (
                and_(incomplete == 0, feeders > 0),
                func.sum(fh.c.received)
                + func.sum(fh.c.local)
                + func.sum(fh.c.loadshed)
                + func.sum(fh.c.loss),
            ),
            else_=None,
        ).label("official"),
    ).select_from(fh)
    for table, on in joins:
        stmt = stmt.join(table, on)
    return stmt.group_by(
        tbl.id, tbl.code, tbl.name, fh.c.local_date, fh.c.local_hour, fh.c.hour_start_at
    ).order_by(tbl.code, fh.c.hour_start_at)


def _bucket_cols(h: Any) -> list[Any]:
    """Aggregates of hourly rows: per measure avg and max; official demand avg, peak (U-13) and where it occurred.
    Ties for the peak go to the earliest hour. Hours without an official demand are excluded and counted."""
    official = h.c.official
    has = official.is_not(None)
    order = (official.desc(), h.c.entry_date, h.c.entry_hour)
    # an hour counts as reporting when at least one feeder-hour was complete (a partial-only hour is missing)
    cols: list[Any] = [
        func.count().filter(h.c.feeders > 0).label("hours"),
        func.sum(h.c.entries).label("entries"),
    ]
    for m in MEASURES:
        cols += [func.avg(h.c[m]).label(f"{m}_avg"), func.max(h.c[m]).label(f"{m}_peak")]
    cols += [
        func.avg(official).label("official_avg"),
        func.max(official).label("official_peak"),
        func.count(official).label("official_hours"),
        func.array_agg(aggregate_order_by(h.c.entry_date, *order))
        .filter(has)[1]
        .label("peak_date"),
        func.array_agg(aggregate_order_by(h.c.entry_hour, *order))
        .filter(has)[1]
        .label("peak_hour"),
    ]
    return cols


def daily_query(*args, **kwargs) -> Select:  # type: ignore[no-untyped-def,type-arg]
    h = hourly_query(*args, **kwargs).subquery()
    cols: list[Any] = [
        h.c.entity_id,
        h.c.entity_code,
        h.c.entity_name,
        h.c.entry_date,
        *_bucket_cols(h),
    ]
    return (
        select(*cols)
        .group_by(h.c.entity_id, h.c.entity_code, h.c.entity_name, h.c.entry_date)
        .order_by(h.c.entity_code, h.c.entry_date)
    )


def period_query(*args, **kwargs) -> Select:  # type: ignore[no-untyped-def,type-arg]
    """REP-2 whole period: one row per entity over the range, from the same hourly rows as Daily and Monthly (so it cannot
    disagree with them): per-measure average and maximum, official average, the U-13 peak with its date and hour."""
    h = hourly_query(*args, **kwargs).subquery()
    cols: list[Any] = [
        h.c.entity_id,
        h.c.entity_code,
        h.c.entity_name,
        func.count(func.distinct(h.c.entry_date)).label("days"),
        *_bucket_cols(h),
    ]
    return (
        select(*cols)
        .group_by(h.c.entity_id, h.c.entity_code, h.c.entity_name)
        .order_by(h.c.entity_code)
    )


def monthly_query(*args, **kwargs) -> Select:  # type: ignore[no-untyped-def,type-arg]
    """Calendar months (Asia/Dhaka business dates) of the hourly rows; a partial first/last month covers only the range."""
    h = hourly_query(*args, **kwargs).subquery()
    month = func.date_trunc(literal_column("'month'"), h.c.entry_date).cast(Date).label("month")
    cols: list[Any] = [
        h.c.entity_id,
        h.c.entity_code,
        h.c.entity_name,
        month,
        func.count(func.distinct(h.c.entry_date)).label("days"),
        *_bucket_cols(h),
    ]
    return (
        select(*cols)
        .group_by(h.c.entity_id, h.c.entity_code, h.c.entity_name, month)
        .order_by(h.c.entity_code, month)
    )


# ---- completeness / missing data (assignment coverage is the denominator) --------------------------
# Expected periods of a feeder-day (Task 10): the periods of the PBS's operational schedule version on that operational date,
# minus the old-grid periods superseded when the next version takes over at the start of the following day (U-5:
# ceil((old day start - new day start) / old period length) when the new day starts earlier). A day without a schedule
# assignment (legacy history) is the 00:00/60-minute day of U-1: 24 periods. Present = distinct period starts.
_FD_CTE = (
    """
WITH days AS (
  SELECT CAST(g AS date) AS day
  FROM generate_series(CAST(:d_from AS timestamp), CAST(:d_to AS timestamp), INTERVAL '1 day') AS g
), fd0 AS (
  SELECT a.id AS assignment_id, a.feeder_id, a.pbs_id, days.day,
         coalesce(v.period_minutes, 60) AS period_minutes, coalesce(v.day_start_minute, 0) AS day_start_minute,
         1440 / coalesce(v.period_minutes, 60)
           - CASE WHEN nv.id IS NOT NULL AND nv.day_start_minute < v.day_start_minute
                  THEN CAST(ceil((v.day_start_minute - nv.day_start_minute) / CAST(v.period_minutes AS numeric)) AS integer)
                  ELSE 0 END AS expected,
         count(DISTINCT e.period_start_at) FILTER (WHERE e.status IN :statuses) AS present,
         count(DISTINCT e.period_start_at) AS any_present,
         array_agg(DISTINCT e.period_number) FILTER (WHERE e.status IN :statuses) AS present_periods
  FROM feeder_pbs_assignments a
  JOIN days ON days.day >= a.effective_from AND (a.effective_to IS NULL OR days.day <= a.effective_to)
  LEFT JOIN pbs_operational_schedule_assignments sa
         ON sa.pbs_id = a.pbs_id AND days.day >= sa.effective_from AND (sa.effective_to IS NULL OR days.day <= sa.effective_to)
  LEFT JOIN operational_schedule_versions v ON v.id = sa.schedule_version_id
  LEFT JOIN pbs_operational_schedule_assignments nsa ON nsa.pbs_id = a.pbs_id AND nsa.effective_from = days.day + 1
  LEFT JOIN operational_schedule_versions nv ON nv.id = nsa.schedule_version_id
  LEFT JOIN hourly_power_entries e ON e.assignment_id = a.id AND e.entry_date = days.day
                                  AND """  # noqa: S608 - fixed whitelists only; every value is bound
    + _hour_sql("e.period_start_at")
    + """
  WHERE (CAST(:pbs_ids AS bigint[]) IS NULL OR a.pbs_id = ANY(CAST(:pbs_ids AS bigint[])))"""  # noqa: S608 - fixed whitelists only; every value is bound
    + _place_sql("a")
    + """
  GROUP BY a.id, a.feeder_id, a.pbs_id, days.day, v.id, v.period_minutes, v.day_start_minute, nv.id, nv.day_start_minute
), fd AS (  -- with an hour window, only the periods whose start falls in it are expected (logic.periods_in_window)
  SELECT fd0.assignment_id, fd0.feeder_id, fd0.pbs_id, fd0.day, fd0.period_minutes, fd0.day_start_minute,
         fd0.present, fd0.any_present, fd0.present_periods, fd0.expected AS expected_day,
         CASE WHEN CAST(:hours AS integer[]) IS NULL THEN fd0.expected
              ELSE (SELECT count(*) FROM generate_series(1, fd0.expected) AS n
                    WHERE ((fd0.day_start_minute + (n - 1) * fd0.period_minutes) % 1440) / 60
                          = ANY(CAST(:hours AS integer[]))) END AS expected
  FROM fd0
)
"""
)
# Fixed whitelist: never interpolate caller input into SQL.
_GROUPS = {
    "pbs": ("p.id", "p.code", "p.name", ""),
    "grid": ("gr.id", "gr.code", "gr.name", "JOIN grids gr ON gr.id = f.grid_id"),
    "zone": ("z.id", "z.code", "z.name", "JOIN zones z ON z.id = p.zone_id"),
}


def _ids(pbs_ids: Collection[int] | None) -> list[int] | None:
    """None = every PBS (only for an unrestricted scope); otherwise the PBS to include (D-04: home + grants, or one chosen)."""
    return None if pbs_ids is None else sorted(pbs_ids)


def _params(
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    pbs_ids: Collection[int] | None,
    place: PlaceFilter | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "statuses": list(statuses),
        "d_from": d_from,
        "d_to": d_to,
        "pbs_ids": _ids(pbs_ids),
        "tz": OPERATIONAL_TIMEZONE,
        **_place_params(place),
        **extra,
    }


def completeness(
    db: Session,
    group_by: str,
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    pbs_ids: Collection[int] | None,
    place: PlaceFilter | None = None,
) -> list[Any]:
    idc, code, name, join = _GROUPS[group_by]
    sql = (
        _FD_CTE
        + f"""
SELECT {idc} AS entity_id, {code} AS entity_code, {name} AS entity_name,
       coalesce(sum(fd.expected), 0) AS expected_periods, coalesce(sum(fd.present), 0) AS present_periods,
       coalesce(sum(fd.any_present), 0) AS any_status_periods
FROM fd JOIN feeders f ON f.id = fd.feeder_id JOIN pbs p ON p.id = fd.pbs_id {join}
GROUP BY 1, 2, 3 ORDER BY 2"""  # noqa: S608 - fixed whitelists only; every value is bound
    )
    stmt = text(sql).bindparams(bindparam("statuses", expanding=True))
    return list(db.execute(stmt, _params(statuses, d_from, d_to, pbs_ids, place)).all())


def missing(
    db: Session,
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    pbs_ids: Collection[int] | None,
    place: PlaceFilter | None,
    limit: int,
    offset: int,
) -> tuple[list[Any], int]:
    base = _FD_CTE
    stmt_rows = text(
        base
        + """
SELECT fd.day AS entry_date, fd.pbs_id, p.code AS pbs_code, f.grid_id, gr.code AS grid_code,
       fd.feeder_id, f.code AS feeder_code, fd.expected, fd.expected_day, fd.present, fd.any_present, fd.present_periods,
       fd.period_minutes, fd.day_start_minute
FROM fd JOIN feeders f ON f.id = fd.feeder_id JOIN grids gr ON gr.id = f.grid_id JOIN pbs p ON p.id = fd.pbs_id
WHERE fd.present < fd.expected
ORDER BY fd.day, p.code, f.code LIMIT :limit OFFSET :offset"""
    ).bindparams(bindparam("statuses", expanding=True))
    stmt_count = text(base + "SELECT count(*) FROM fd WHERE fd.present < fd.expected").bindparams(  # noqa: S608 - fixed whitelists only; every value is bound
        bindparam("statuses", expanding=True)
    )
    p = _params(statuses, d_from, d_to, pbs_ids, place)
    return list(db.execute(stmt_rows, {**p, "limit": limit, "offset": offset}).all()), int(
        db.execute(stmt_count, p).scalar_one()
    )


# REP-2 R-7 Late entries: one row per PBS and operational date. A late write is either the entry's first recording (`is_late`,
# with its `late_reason` and `first_recorded_at`) or a later value write flagged on its revision (`is_late_write`, reason in
# `change_reason`, revision_no > 1: revision 1 IS the first recording). Backfilled legacy rows were never judged.
_LATE_CTE = (
    """
WITH le AS (
  SELECT e.id, e.entry_date, e.pbs_id, e.is_late, e.late_reason, e.first_recorded_at, e.period_backfilled
  FROM hourly_power_entries e
  WHERE e.status IN :statuses
    AND e.entry_date BETWEEN CAST(:d_from AS date) AND CAST(:d_to AS date)
    AND (CAST(:pbs_ids AS bigint[]) IS NULL OR e.pbs_id = ANY(CAST(:pbs_ids AS bigint[])))"""  # noqa: S608 - fixed whitelists only; every value is bound
    + _place_sql("e")
    + "\n    AND "
    + _hour_sql("e.period_start_at")
    + """
),
lw AS (
  SELECT le.entry_date, le.pbs_id, le.first_recorded_at AS at, le.late_reason AS reason, true AS first_write
  FROM le WHERE le.is_late AND NOT le.period_backfilled
  UNION ALL
  SELECT le.entry_date, le.pbs_id, r.server_received_at, r.change_reason, false
  FROM le JOIN hourly_power_entry_revisions r ON r.entry_id = le.id
  WHERE r.is_late_write AND r.revision_no > 1
),
day AS (
  SELECT le.entry_date, le.pbs_id, count(*) AS entries,
         count(*) FILTER (WHERE le.period_backfilled) AS not_judged,
         count(*) FILTER (WHERE le.is_late AND NOT le.period_backfilled) AS late_first
  FROM le GROUP BY le.entry_date, le.pbs_id
)
"""
)


def late_entries(
    db: Session,
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    pbs_ids: Collection[int] | None,
    place: PlaceFilter | None,
    limit: int,
    offset: int,
) -> tuple[list[Any], int]:
    rows = text(
        _LATE_CTE  # noqa: S608 - fixed SQL only; every value is bound
        + """
SELECT day.entry_date, day.pbs_id, p.code AS pbs_code, p.name AS pbs_name, day.entries, day.not_judged, day.late_first,
       (SELECT count(*) FROM lw WHERE lw.entry_date = day.entry_date AND lw.pbs_id = day.pbs_id AND NOT lw.first_write)
         AS late_edits,
       (SELECT max(lw.at) FROM lw WHERE lw.entry_date = day.entry_date AND lw.pbs_id = day.pbs_id) AS latest_late_at,
       ARRAY(SELECT r.reason FROM (
               SELECT lw.reason, max(lw.at) AS at FROM lw
               WHERE lw.entry_date = day.entry_date AND lw.pbs_id = day.pbs_id AND lw.reason IS NOT NULL
               GROUP BY lw.reason ORDER BY max(lw.at) DESC NULLS LAST, lw.reason LIMIT :reasons) r
             ORDER BY r.at DESC NULLS LAST, r.reason) AS late_reasons
FROM day JOIN pbs p ON p.id = day.pbs_id
ORDER BY day.entry_date, p.code LIMIT :limit OFFSET :offset"""
    ).bindparams(bindparam("statuses", expanding=True))
    count = text(_LATE_CTE + "SELECT count(*) FROM day").bindparams(  # noqa: S608 - fixed SQL only
        bindparam("statuses", expanding=True)
    )
    p = _params(statuses, d_from, d_to, pbs_ids, place, reasons=LATE_REASONS_SHOWN)
    return list(db.execute(rows, {**p, "limit": limit, "offset": offset}).all()), int(
        db.execute(count, p).scalar_one()
    )


def entry_stats(
    db: Session,
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    pbs_ids: Collection[int] | None,
    place: PlaceFilter | None = None,
) -> list[Any]:
    stmt = text(
        """
SELECT e.pbs_id,
  count(*) AS total_entries,
  count(*) FILTER (WHERE e.status IN :statuses) AS eligible_entries,
  count(*) FILTER (WHERE e.status = 'DRAFT') AS s_draft,
  count(*) FILTER (WHERE e.status = 'SUBMITTED') AS s_submitted,
  count(*) FILTER (WHERE e.status = 'APPROVED') AS s_approved,
  count(*) FILTER (WHERE e.status = 'CORRECTED') AS s_corrected,
  count(*) FILTER (WHERE e.status = 'LOCKED') AS s_locked,
  count(*) FILTER (WHERE e.status IN :statuses AND e.received_from_grid_mw IS NULL) AS null_received,
  count(*) FILTER (WHERE e.status IN :statuses AND e.local_generation_mw IS NULL) AS null_local,
  count(*) FILTER (WHERE e.status IN :statuses AND e.loadshed_mw IS NULL) AS null_loadshed,
  count(*) FILTER (WHERE e.status IN :statuses AND e.demand_mw IS NULL) AS null_demand,
  count(*) FILTER (WHERE e.status IN :statuses AND e.loss_mw IS NULL) AS null_loss,
  count(*) FILTER (WHERE EXISTS (SELECT 1 FROM hourly_power_entry_revisions r
                                 WHERE r.entry_id = e.id AND r.revision_no > 1)) AS revised_entries
FROM hourly_power_entries e
WHERE e.entry_date >= CAST(:d_from AS date) AND e.entry_date <= CAST(:d_to AS date)
  AND (CAST(:pbs_ids AS bigint[]) IS NULL OR e.pbs_id = ANY(CAST(:pbs_ids AS bigint[])))"""  # noqa: S608 - fixed whitelists only; every value is bound
        + _place_sql("e")
        + "\n  AND "
        + _hour_sql("e.period_start_at")
        + """
GROUP BY e.pbs_id"""
    ).bindparams(bindparam("statuses", expanding=True))
    return list(db.execute(stmt, _params(statuses, d_from, d_to, pbs_ids, place)).all())


# ---- TOU report (Task 8) ----------------------------------------------------------------------------------------------------------
# Fixed whitelists: never interpolate caller input into SQL.
_TOU_ENTITY = {
    "pbs": "JOIN pbs ent ON ent.id = fh.pbs_id",
    "grid": "JOIN feeders f ON f.id = fh.feeder_id JOIN grids ent ON ent.id = f.grid_id",  # grid via the FEEDER
    "zone": "JOIN pbs p ON p.id = fh.pbs_id JOIN zones ent ON ent.id = p.zone_id",  # the entry's PBS -> its zone
    "feeder": "JOIN feeders ent ON ent.id = fh.feeder_id",  # REP-2: the feeder itself
}
_TOU_PERIOD = {  # (period_date expression, hour_of_day expression)
    "SUMMARY": ("CAST(NULL AS date)", "CAST(NULL AS integer)"),
    "DAILY": ("eh.entry_date", "CAST(NULL AS integer)"),
    "MONTHLY": ("CAST(date_trunc('month', eh.entry_date) AS date)", "CAST(NULL AS integer)"),
    "HOUR_OF_DAY": ("CAST(NULL AS date)", "eh.entry_hour"),
}
_TOU_CTE = (
    """
WITH fh AS ("""  # noqa: S608 - fixed whitelists only; every value is bound
    + FEEDER_HOURS_SQL.replace("{", "{{").replace("}", "}}")
    + """
), cls AS (
  SELECT * FROM jsonb_to_recordset(CAST(:cls AS jsonb))
    AS x(version_id bigint, is_holiday boolean, hour integer, bucket text, holiday_fallback boolean)
), h AS (   -- one row per entity, PBS and clock hour: complete feeder-hours summed (a partial-only hour is missing)
  SELECT ent.id AS entity_id, ent.code AS entity_code, ent.name AS entity_name, fh.pbs_id,
         fh.local_date AS entry_date, fh.local_hour AS entry_hour,
         sum(fh.received) AS received, sum(fh.local) AS local, sum(fh.loadshed) AS loadshed,
         sum(fh.demand) AS demand, sum(fh.loss) AS loss, sum(fh.entries) FILTER (WHERE fh.complete) AS entries,
         sum(fh.incomplete) FILTER (WHERE fh.complete) AS incomplete
  FROM fh {entity_join}
  GROUP BY ent.id, ent.code, ent.name, fh.pbs_id, fh.local_date, fh.local_hour
  HAVING count(*) FILTER (WHERE fh.complete) > 0
), c AS (   -- classified by the PBS's own TOU assignment on that date and the pinned holiday calendar
  SELECT h.*, a.tou_schedule_version_id AS version_id,
         (h.entry_date = ANY(CAST(:holidays AS date[]))) AS is_holiday,
         CASE WHEN a.id IS NULL THEN 'UNCLASSIFIED' ELSE cls.bucket END AS bucket,
         coalesce(cls.holiday_fallback, false) AS holiday_fallback
  FROM h
  LEFT JOIN pbs_tou_schedule_assignments a
         ON a.pbs_id = h.pbs_id AND h.entry_date >= a.effective_from AND (a.effective_to IS NULL OR h.entry_date <= a.effective_to)
  LEFT JOIN cls ON cls.version_id = a.tou_schedule_version_id AND cls.hour = h.entry_hour
               AND cls.is_holiday = (h.entry_date = ANY(CAST(:holidays AS date[])))
), eh AS (  -- one row per entity, bucket and hour (PBS of the same bucket summed)
  SELECT entity_id, entity_code, entity_name, bucket, is_holiday, entry_date, entry_hour,
         sum(received) AS received, sum(local) AS local, sum(loadshed) AS loadshed, sum(demand) AS demand, sum(loss) AS loss,
         sum(entries) AS entries, sum(incomplete) AS incomplete, bool_or(holiday_fallback) AS holiday_fallback,
         CASE WHEN sum(incomplete) = 0 THEN sum(received) + sum(local) + sum(loadshed) + sum(loss) END AS official
  FROM c GROUP BY entity_id, entity_code, entity_name, bucket, is_holiday, entry_date, entry_hour
)
"""
)


def _tou_params(
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    pbs_ids: Collection[int] | None,
    place: PlaceFilter,
    cls: str,
    holidays: list[date],
) -> dict[str, Any]:
    return {
        "statuses": list(statuses),
        "d_from": d_from,
        "d_to": d_to,
        "pbs_ids": _ids(pbs_ids),
        **_place_params(place),
        "cls": cls,
        "holidays": holidays,
        "tz": OPERATIONAL_TIMEZONE,
    }


def tou_report(
    db: Session,
    entity: str,
    grain: str,
    statuses: tuple[str, ...],
    d_from: date,
    d_to: date,
    pbs_ids: Collection[int] | None,
    place: PlaceFilter,
    cls: str,
    holidays: list[date],
    limit: int,
    offset: int,
) -> tuple[list[Any], int, list[int]]:
    """Rows per entity, period, day type and bucket; the total row count; the TOU versions actually used."""
    cte = _TOU_CTE.format(entity_join=_TOU_ENTITY[entity])
    period, hour = _TOU_PERIOD[grain]
    order = "official DESC, eh.entry_date, eh.entry_hour"
    rows_sql = (
        cte  # noqa: S608 - fixed whitelists only; every value is bound
        + f"""
, g AS (
  SELECT entity_id, entity_code, entity_name, {period} AS period_date, {hour} AS hour_of_day,
         CASE WHEN is_holiday THEN 'HOLIDAY' ELSE 'NORMAL' END AS day_type, bucket,
         count(*) AS hours, sum(entries) AS entries, count(*) FILTER (WHERE holiday_fallback) AS fallback_hours,
         avg(received) AS received_avg, max(received) AS received_max, avg(local) AS local_avg, max(local) AS local_max,
         avg(loadshed) AS loadshed_avg, max(loadshed) AS loadshed_max, avg(loss) AS loss_avg, max(loss) AS loss_max,
         avg(demand) AS demand_avg, max(demand) AS demand_max,
         avg(official) AS official_avg, max(official) AS official_peak, count(official) AS official_hours,
         (array_agg(eh.entry_date ORDER BY {order}) FILTER (WHERE official IS NOT NULL))[1] AS peak_date,
         (array_agg(eh.entry_hour ORDER BY {order}) FILTER (WHERE official IS NOT NULL))[1] AS peak_hour
  FROM eh GROUP BY 1, 2, 3, 4, 5, 6, 7
)
SELECT g.*, count(*) OVER () AS total_rows FROM g
ORDER BY entity_code, period_date NULLS FIRST, hour_of_day NULLS FIRST, day_type DESC,
         array_position(ARRAY['PEAK','OFF_PEAK','SUPER_OFF_PEAK','MIXED','UNCLASSIFIED'], bucket)
LIMIT :limit OFFSET :offset"""  # noqa: S608 - fixed whitelists only; every value is bound
    )
    params = _tou_params(statuses, d_from, d_to, pbs_ids, place, cls, holidays)
    rows = list(
        db.execute(
            text(rows_sql).bindparams(bindparam("statuses", expanding=True)),
            {**params, "limit": limit, "offset": offset},
        ).all()
    )
    if rows:
        total = int(rows[0].total_rows)
    else:  # an offset past the end still reports the real total
        total = int(
            db.execute(
                text(
                    cte  # noqa: S608 - fixed whitelists only; every value is bound
                    + "SELECT count(*) FROM (SELECT 1 FROM eh GROUP BY entity_id, bucket, is_holiday, "  # noqa: S608 - fixed whitelists only; every value is bound
                    f"{period.replace('eh.', '')}, {hour.replace('eh.', '')}) x"
                ).bindparams(bindparam("statuses", expanding=True)),
                params,
            ).scalar_one()
        )
    versions = [
        int(v)
        for v in db.scalars(
            text(
                cte + "SELECT DISTINCT version_id FROM c WHERE version_id IS NOT NULL ORDER BY 1"  # noqa: S608 - fixed whitelists only; every value is bound
            ).bindparams(bindparam("statuses", expanding=True)),
            params,
        )
    ]
    return rows, total, versions


def tou_versions_overlapping(db: Session, d_from: date, d_to: date) -> list[int]:
    """Every TOU version assigned to any PBS on some day of the range (their hour tables are built in Python)."""
    stmt = text("""SELECT DISTINCT tou_schedule_version_id FROM pbs_tou_schedule_assignments
                   WHERE effective_from <= CAST(:d_to AS date) AND (effective_to IS NULL OR effective_to >= CAST(:d_from AS date))""")
    return [int(v) for v in db.scalars(stmt, {"d_from": d_from, "d_to": d_to})]
