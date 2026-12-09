from collections.abc import Collection
from datetime import date
from typing import Any

from sqlalchemy import Select, bindparam, func, select, text
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.data_entry.models import HourlyPowerEntry as E
from app.features.feeders.models import Feeder
from app.features.grids.models import Grid
from app.features.pbs.models import Pbs
from app.features.zones.models import Zone

MEASURES = ("received", "local", "loadshed", "demand", "loss")


def _entity(entity: str):  # type: ignore[no-untyped-def]
    if entity == "pbs":
        return Pbs, [(Pbs, Pbs.id == E.pbs_id)]
    if entity == "grid":  # grid comes from the FEEDER; a grid is never attached to a zone or PBS directly
        return Grid, [(Feeder, Feeder.id == E.feeder_id), (Grid, Grid.id == Feeder.grid_id)]
    # zone: the entry's PBS (= assignment effective when measured) -> that PBS's zone
    return Zone, [(Pbs, Pbs.id == E.pbs_id), (Zone, Zone.id == Pbs.zone_id)]


def hourly_query(entity: str, scope: Scope, statuses: tuple[str, ...], d_from: date, d_to: date,
                 entity_id: int | None) -> Select:  # type: ignore[type-arg]
    tbl, joins = _entity(entity)
    stmt = select(
        tbl.id.label("entity_id"), tbl.code.label("entity_code"), tbl.name.label("entity_name"),
        E.entry_date, E.entry_hour,
        func.sum(E.received_from_grid_mw).label("received"),
        func.sum(E.local_generation_mw).label("local"),
        func.sum(E.loadshed_mw).label("loadshed"),
        func.sum(E.demand_mw).label("demand"),
        func.sum(E.loss_mw).label("loss"),
        func.count(func.distinct(E.feeder_id)).label("feeders"),
        func.count(E.id).label("entries"),
    ).select_from(E)
    for table, on in joins:
        stmt = stmt.join(table, on)
    stmt = stmt.where(E.status.in_(statuses), E.entry_date >= d_from, E.entry_date <= d_to)
    if scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(E.pbs_id.in_(scope.readable_pbs_ids))  # a PBS user's grid/zone totals contain only their readable PBS (home + D-04 grants)
    if entity_id is not None:
        stmt = stmt.where(tbl.id == entity_id)
    return (stmt.group_by(tbl.id, tbl.code, tbl.name, E.entry_date, E.entry_hour)
            .order_by(tbl.code, E.entry_date, E.entry_hour))


def daily_query(*args, **kwargs) -> Select:  # type: ignore[no-untyped-def,type-arg]
    h = hourly_query(*args, **kwargs).subquery()
    cols: list[Any] = [h.c.entity_id, h.c.entity_code, h.c.entity_name, h.c.entry_date,
                       func.count(h.c.entry_hour).label("hours"), func.sum(h.c.entries).label("entries")]
    for m in MEASURES:
        cols += [func.avg(h.c[m]).label(f"{m}_avg"), func.max(h.c[m]).label(f"{m}_peak")]
    return (select(*cols).group_by(h.c.entity_id, h.c.entity_code, h.c.entity_name, h.c.entry_date)
            .order_by(h.c.entity_code, h.c.entry_date))


# ---- completeness / missing data (assignment coverage is the denominator) --------------------------
_FD_CTE = """
WITH days AS (
  SELECT CAST(g AS date) AS day
  FROM generate_series(CAST(:d_from AS timestamp), CAST(:d_to AS timestamp), INTERVAL '1 day') AS g
), fd AS (
  SELECT a.id AS assignment_id, a.feeder_id, a.pbs_id, days.day,
         count(DISTINCT e.entry_hour) FILTER (WHERE e.status IN :statuses) AS present,
         count(DISTINCT e.entry_hour) AS any_present,
         array_agg(DISTINCT e.entry_hour) FILTER (WHERE e.status IN :statuses) AS present_hours
  FROM feeder_pbs_assignments a
  JOIN days ON days.day >= a.effective_from AND (a.effective_to IS NULL OR days.day <= a.effective_to)
  LEFT JOIN hourly_power_entries e ON e.assignment_id = a.id AND e.entry_date = days.day
  WHERE (CAST(:pbs_ids AS bigint[]) IS NULL OR a.pbs_id = ANY(CAST(:pbs_ids AS bigint[])))
    AND (CAST(:feeder_id AS bigint) IS NULL OR a.feeder_id = CAST(:feeder_id AS bigint))
  GROUP BY a.id, a.feeder_id, a.pbs_id, days.day
)
"""
# Fixed whitelist: never interpolate caller input into SQL.
_GROUPS = {
    "pbs": ("p.id", "p.code", "p.name", ""),
    "grid": ("gr.id", "gr.code", "gr.name", "JOIN grids gr ON gr.id = f.grid_id"),
    "zone": ("z.id", "z.code", "z.name", "JOIN zones z ON z.id = p.zone_id"),
}


def _ids(pbs_ids: Collection[int] | None) -> list[int] | None:
    """None = every PBS (only for an unrestricted scope); otherwise the PBS to include (D-04: home + grants, or one chosen)."""
    return None if pbs_ids is None else sorted(pbs_ids)


def _params(statuses: tuple[str, ...], d_from: date, d_to: date, pbs_ids: Collection[int] | None,
            feeder_id: int | None = None, **extra: Any) -> dict[str, Any]:
    return {"statuses": list(statuses), "d_from": d_from, "d_to": d_to, "pbs_ids": _ids(pbs_ids),
            "feeder_id": feeder_id, **extra}


def completeness(db: Session, group_by: str, statuses: tuple[str, ...], d_from: date, d_to: date,
                 pbs_ids: Collection[int] | None) -> list[Any]:
    idc, code, name, join = _GROUPS[group_by]
    sql = (_FD_CTE + f"""
SELECT {idc} AS entity_id, {code} AS entity_code, {name} AS entity_name,
       count(*) * 24 AS expected_hours, coalesce(sum(fd.present), 0) AS present_hours,
       coalesce(sum(fd.any_present), 0) AS any_status_hours
FROM fd JOIN feeders f ON f.id = fd.feeder_id JOIN pbs p ON p.id = fd.pbs_id {join}
GROUP BY 1, 2, 3 ORDER BY 2""")
    stmt = text(sql).bindparams(bindparam("statuses", expanding=True))
    return list(db.execute(stmt, _params(statuses, d_from, d_to, pbs_ids)).all())


def missing(db: Session, statuses: tuple[str, ...], d_from: date, d_to: date, pbs_ids: Collection[int] | None,
            feeder_id: int | None, limit: int, offset: int) -> tuple[list[Any], int]:
    base = _FD_CTE
    stmt_rows = text(base + """
SELECT fd.day AS entry_date, fd.pbs_id, p.code AS pbs_code, f.grid_id, gr.code AS grid_code,
       fd.feeder_id, f.code AS feeder_code, fd.present, fd.any_present, fd.present_hours
FROM fd JOIN feeders f ON f.id = fd.feeder_id JOIN grids gr ON gr.id = f.grid_id JOIN pbs p ON p.id = fd.pbs_id
WHERE fd.present < 24
ORDER BY fd.day, p.code, f.code LIMIT :limit OFFSET :offset""").bindparams(bindparam("statuses", expanding=True))
    stmt_count = text(base + "SELECT count(*) FROM fd WHERE fd.present < 24").bindparams(
        bindparam("statuses", expanding=True))
    p = _params(statuses, d_from, d_to, pbs_ids, feeder_id)
    return list(db.execute(stmt_rows, {**p, "limit": limit, "offset": offset}).all()), int(db.execute(stmt_count, p).scalar_one())


def entry_stats(db: Session, statuses: tuple[str, ...], d_from: date, d_to: date, pbs_ids: Collection[int] | None) -> list[Any]:
    stmt = text("""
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
  AND (CAST(:pbs_ids AS bigint[]) IS NULL OR e.pbs_id = ANY(CAST(:pbs_ids AS bigint[])))
GROUP BY e.pbs_id""").bindparams(bindparam("statuses", expanding=True))
    return list(db.execute(stmt, {"statuses": list(statuses), "d_from": d_from, "d_to": d_to, "pbs_ids": _ids(pbs_ids)}).all())
