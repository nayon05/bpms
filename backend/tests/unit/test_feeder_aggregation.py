"""Feeder-based aggregation (GF-1..GF-15, plan revision 2): pure logic, no database.

Ports every rule of the former Zone (ZF-1..ZF-4) and Grid (GF-1..GF-9) logic tests to the one shared engine; where a decision
changed a rule (GF-9a: an unassigned feeder counts nowhere; activity is a FEEDER property), the test says so."""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.features.forecasting.aggregation import (
    AssignmentSpan,
    FeederForecast,
    FeederRef,
    HourStatus,
    aggregate,
    aggregate_hour,
    assigned_pbs,
    attribute,
    breb_member,
    day_hours,
    grid_member,
    operational_date,
    pbs_member,
    select_forecasts,
    zone_member,
)

D = date(2026, 1, 10)
T = datetime(2026, 1, 10, 4, 0, tzinfo=UTC)  # 10:00 Asia/Dhaka
G = datetime(2026, 1, 10, 3, 0, tzinfo=UTC)
F1, F2, F3 = (
    FeederRef(1, "F1", "One", True, 100),
    FeederRef(2, "F2", "Two", True, 100),
    FeederRef(3, "F3", "Three", True, 100),
)
OFF = FeederRef(4, "F4", "Four", False, 100)
OTHER_GRID = FeederRef(9, "F9", "Nine", True, 200)
_ids = iter(range(1, 10**9))


def fc(
    feeder: int, mw: str, *, ts: datetime = T, model: int = 10, gen: datetime = G, target: int = 1
) -> FeederForecast:
    return FeederForecast(next(_ids), feeder, target, ts, 1, Decimal(mw), model, gen, gen, "OK")


def span(
    feeder: int, pbs: int, start: date = date(2025, 1, 1), end: date | None = None
) -> AssignmentSpan:
    return AssignmentSpan(feeder, pbs, start, end)


def keyed(*rows: FeederForecast) -> dict[tuple[int, datetime], FeederForecast]:
    return {(r.feeder_id, r.target_ts): r for r in rows}


def att(
    feeders: list[FeederRef], pbs: dict[int, int], hours: list[datetime] | None = None
) -> dict[tuple[int, datetime], int]:
    return attribute(hours or [T], feeders, [span(f, p) for f, p in pbs.items()])


ALL_IN_P1 = {1: 1, 2: 1, 3: 1, 4: 1}


def p1_hour(feeders: list[FeederRef], *rows: FeederForecast):  # type: ignore[no-untyped-def]
    return aggregate_hour(
        T, feeders, att(feeders, {f.id: 1 for f in feeders}), keyed(*rows), pbs_member(1)
    )


# ---- status and value (ported from the Zone and Grid logic tests) -------------------------------
def test_all_available_is_the_complete_exact_sum() -> None:
    h = p1_hour([F1, F2, F3], fc(1, "100.125"), fc(2, "150.250"), fc(3, "0.001"))
    assert h.status is HourStatus.COMPLETE and h.forecast_mw == Decimal("250.376")
    assert (h.available_feeder_count, h.total_feeder_count, h.missing) == (3, 3, ())


def test_the_owner_example_one_missing_is_partial_250_never_a_total() -> None:
    h = p1_hour([F1, F2, F3], fc(1, "100"), fc(2, "150"))
    assert h.status is HourStatus.PARTIAL and h.forecast_mw == Decimal("250")
    assert (h.available_feeder_count, h.total_feeder_count) == (2, 3)
    assert [f.code for f, _ in h.missing] == ["F3"]


def test_several_missing_are_all_named() -> None:
    h = p1_hour([F1, F2, F3], fc(2, "150"))
    assert h.status is HourStatus.PARTIAL and h.forecast_mw == Decimal("150")
    assert [f.code for f, _ in h.missing] == ["F1", "F3"]


def test_all_missing_has_no_number_never_zero() -> None:
    h = p1_hour([F1, F2, F3])
    assert h.status is HourStatus.MISSING and h.forecast_mw is None
    assert (h.available_feeder_count, h.total_feeder_count, len(h.missing)) == (0, 3, 3)


def test_a_zero_forecast_is_a_real_value_not_a_missing_one() -> None:
    h = p1_hour([F1, F2], fc(1, "0"), fc(2, "0"))
    assert h.status is HourStatus.COMPLETE and h.forecast_mw == Decimal("0")


def test_an_empty_group_is_missing_with_nothing_expected() -> None:
    h = p1_hour([])
    assert h.status is HourStatus.MISSING and h.forecast_mw is None and h.total_feeder_count == 0


def test_inactive_feeder_is_expected_only_when_it_has_a_forecast() -> None:
    # ZF-4 / GF-9, now a FEEDER property (GF-9a)
    without = p1_hour([F1, OFF], fc(1, "5"))
    assert without.status is HourStatus.COMPLETE and without.total_feeder_count == 1
    with_it = p1_hour([F1, OFF], fc(1, "5"), fc(4, "7"))
    assert with_it.status is HourStatus.COMPLETE and with_it.forecast_mw == Decimal("12")
    assert (with_it.available_feeder_count, with_it.total_feeder_count) == (2, 2)


def test_a_feeder_listed_twice_is_refused() -> None:
    with pytest.raises(ValueError, match="twice"):
        p1_hour([F1, F1], fc(1, "1"))


def test_a_forecast_keyed_under_the_wrong_feeder_is_refused_never_summed() -> None:
    with pytest.raises(ValueError, match="wrong feeder"):
        aggregate_hour(
            T, [F1, F2], att([F1, F2], {1: 1, 2: 1}), {(1, T): fc(2, "1")}, pbs_member(1)
        )


def test_sources_keep_the_stored_values_and_their_pbs() -> None:
    a, b = fc(1, "12.345", model=7), fc(2, "1.000", model=8)
    h = p1_hour([F1, F2], a, b)
    assert [
        (
            s.feeder.id,
            s.pbs_id,
            s.forecast.predicted_mw,
            s.forecast.model_version_id,
            s.forecast.forecast_id,
        )
        for s in h.sources
    ] == [
        (1, 1, Decimal("12.345"), 7, a.forecast_id),
        (2, 1, Decimal("1.000"), 8, b.forecast_id),
    ]


def test_day_hours_are_the_24_dhaka_clock_hours() -> None:
    hours = day_hours(D)
    assert len(hours) == 24
    assert hours[0] == datetime(2026, 1, 9, 18, 0, tzinfo=UTC)
    assert hours[-1] == datetime(2026, 1, 10, 17, 0, tzinfo=UTC)
    assert all(b - a == timedelta(hours=1) for a, b in zip(hours, hours[1:], strict=False))


def test_each_hour_has_its_own_status() -> None:
    hours = day_hours(D)
    rows = keyed(fc(1, "10", ts=hours[0]), fc(2, "20", ts=hours[0]), fc(1, "11", ts=hours[1]))
    day = aggregate(hours, [F1, F2], att([F1, F2], {1: 1, 2: 1}, hours), rows, pbs_member(1))
    assert [h.status for h in day[:3]] == [
        HourStatus.COMPLETE,
        HourStatus.PARTIAL,
        HourStatus.MISSING,
    ]
    assert [h.forecast_mw for h in day[:3]] == [Decimal("30"), Decimal("11"), None]
    assert all(h.status is HourStatus.MISSING for h in day[2:])


def test_each_hour_with_no_forecast_at_all_is_missing() -> None:
    hours = day_hours(D)
    day = aggregate(
        hours, [F1], att([F1], {1: 1}, hours), keyed(fc(1, "1", ts=hours[0])), pbs_member(1)
    )
    assert day[0].status is HourStatus.COMPLETE
    assert all(h.status is HourStatus.MISSING and h.forecast_mw is None for h in day[1:])


def test_a_forecast_outside_the_requested_hours_is_refused() -> None:
    hours = day_hours(D)
    with pytest.raises(ValueError, match="outside"):
        aggregate(
            hours,
            [F1],
            att([F1], {1: 1}, hours),
            keyed(fc(1, "1", ts=hours[-1] + timedelta(hours=1))),
            pbs_member(1),
        )


# ---- Grid membership (GF-2) and GF-9a ----------------------------------------------------------
def test_a_feeder_of_another_grid_is_never_summed_into_the_grid() -> None:
    feeders = [F1, OTHER_GRID]
    member, static = grid_member(100)
    h = aggregate_hour(
        T, feeders, att(feeders, {1: 1, 9: 1}), keyed(fc(1, "1"), fc(9, "999")), member, static
    )
    assert h.forecast_mw == Decimal("1") and [s.feeder.id for s in h.sources] == [1]
    assert h.excluded_unassigned == ()


def test_gf9a_an_unassigned_feeder_is_not_expected_and_its_forecast_is_excluded_from_every_level() -> (
    None
):
    feeders = [F1, F2]
    attribution = att(feeders, {1: 1})  # F2 has no assignment in this hour
    rows = keyed(fc(1, "10"), fc(2, "500"))
    gm, gs = grid_member(100)
    bm, bs = breb_member()
    grid = aggregate_hour(T, feeders, attribution, rows, gm, gs)
    pbs = aggregate_hour(T, feeders, attribution, rows, pbs_member(1))
    zone = aggregate_hour(T, feeders, attribution, rows, zone_member(frozenset({1, 2})))
    breb = aggregate_hour(T, feeders, attribution, rows, bm, bs)
    for h in (grid, pbs, zone, breb):
        assert (
            h.status is HourStatus.COMPLETE
            and h.forecast_mw == Decimal("10")
            and h.total_feeder_count == 1
        )
    assert [f.feeder_id for f in grid.excluded_unassigned] == [
        2
    ]  # listed for traceability, never summed
    assert [f.feeder_id for f in breb.excluded_unassigned] == [2]


def test_gf9a_an_unassigned_feeder_without_a_forecast_does_not_make_the_grid_partial() -> None:
    gm, gs = grid_member(100)
    h = aggregate_hour(T, [F1, F2], att([F1, F2], {1: 1}), keyed(fc(1, "3")), gm, gs)
    assert h.status is HourStatus.COMPLETE and h.total_feeder_count == 1


# ---- attribution (GF-10) -----------------------------------------------------------------------
def test_historical_reassignment_each_hour_uses_the_assignment_effective_then() -> None:
    # F1 served PBS 1 until 2026-01-10 and PBS 2 from 2026-01-11 (adjacent inclusive periods)
    spans = [span(1, 1, date(2025, 1, 1), date(2026, 1, 10)), span(1, 2, date(2026, 1, 11))]
    day10, day11 = day_hours(date(2026, 1, 10)), day_hours(date(2026, 1, 11))
    hours = day10 + day11
    attribution = attribute(hours, [F1], spans)
    assert {attribution[(1, h)] for h in day10} == {1} and {attribution[(1, h)] for h in day11} == {
        2
    }
    rows = keyed(*(fc(1, "4", ts=h) for h in hours))
    p1 = aggregate(hours, [F1], attribution, rows, pbs_member(1))
    p2 = aggregate(hours, [F1], attribution, rows, pbs_member(2))
    assert [h.forecast_mw for h in p1] == [Decimal("4")] * 24 + [None] * 24
    assert [h.forecast_mw for h in p2] == [None] * 24 + [Decimal("4")] * 24
    # the hours outside a PBS's period are not "missing" for that PBS: nothing was expected there
    assert all(h.total_feeder_count == 0 for h in p1[24:])


def test_a_gap_between_assignments_is_unassigned() -> None:
    spans = [span(1, 1, date(2025, 1, 1), date(2026, 1, 9)), span(1, 2, date(2026, 1, 11))]
    assert all(assigned_pbs(h, spans) is None for h in day_hours(date(2026, 1, 10)))


def test_the_hour_belongs_to_the_operational_date_of_the_pbs_schedule() -> None:
    # PBS 1 days start at 06:00: the clock hour 2026-01-11 03:00 Dhaka belongs to operational date 2026-01-10
    start6 = lambda _p, _d: 360  # noqa: E731
    h = datetime(2026, 1, 10, 21, 0, tzinfo=UTC)  # 03:00 on 2026-01-11 in Dhaka
    assert operational_date(h, 1, start6) == date(2026, 1, 10)
    assert operational_date(h, 1, lambda _p, _d: 0) == date(2026, 1, 11)
    spans = [span(1, 1, date(2025, 1, 1), date(2026, 1, 10))]
    assert assigned_pbs(h, spans, start6) == 1
    assert assigned_pbs(h, spans) is None


def test_when_two_assignments_claim_one_clock_hour_the_later_one_wins() -> None:
    # old PBS 1 (day start 06:00) ends 01-10; new PBS 2 (day start 00:00) starts 01-11; 03:00 on 01-11 is claimed by both
    starts = {1: 360, 2: 0}
    h = datetime(2026, 1, 10, 21, 0, tzinfo=UTC)
    spans = [span(1, 1, date(2025, 1, 1), date(2026, 1, 10)), span(1, 2, date(2026, 1, 11))]
    assert assigned_pbs(h, spans, lambda p, _d: starts[p]) == 2


# ---- selection (GF-15) ---------------------------------------------------------------------------
def test_one_forecast_per_feeder_hour_latest_generation_then_highest_model() -> None:
    old = fc(1, "1", model=20, gen=G)
    new = fc(1, "2", model=10, gen=G + timedelta(minutes=5))
    tie = fc(1, "3", model=11, gen=G + timedelta(minutes=5))
    chosen = select_forecasts([old, new, tie])
    assert list(chosen) == [(1, T)] and chosen[(1, T)].predicted_mw == Decimal("3")


def test_selection_refuses_mixing_targets() -> None:
    with pytest.raises(ValueError, match="several target"):
        select_forecasts([fc(1, "1", target=1), fc(2, "1", target=2)])


# ---- cross-level reconciliation (property test, fixed seeds) -------------------------------------
@pytest.mark.parametrize("seed", range(40))
def test_reconciliation_every_feeder_hour_counts_once_at_every_level(seed: int) -> None:
    rnd = random.Random(seed)
    hours = day_hours(D)[:6]
    grids = [100, 200, 300]
    zones = {10: frozenset({1, 2}), 20: frozenset({3}), 30: frozenset({4, 5})}
    pbs_ids = [1, 2, 3, 4, 5]
    feeders = [
        FeederRef(i, f"F{i}", f"F{i}", rnd.random() > 0.2, rnd.choice(grids)) for i in range(1, 16)
    ]
    spans: list[AssignmentSpan] = []
    for f in feeders:
        r = rnd.random()
        if r < 0.15:
            continue  # never assigned
        if r < 0.4:  # reassigned at the day boundary: some hours of the window may fall in each
            spans.append(span(f.id, rnd.choice(pbs_ids), date(2025, 1, 1), D - timedelta(days=1)))
            spans.append(span(f.id, rnd.choice(pbs_ids), D))
        else:
            spans.append(
                span(
                    f.id,
                    rnd.choice(pbs_ids),
                    rnd.choice([date(2025, 1, 1), D, D + timedelta(days=1)]),
                )
            )
    attribution = attribute(hours, feeders, spans)
    rows = keyed(
        *(
            fc(f.id, f"{rnd.randint(0, 50000) / 1000}", ts=h)
            for f in feeders
            for h in hours
            if rnd.random() < 0.8
        )
    )
    bm, bs = breb_member()
    breb = aggregate(hours, feeders, attribution, rows, bm, bs)
    by_pbs = {p: aggregate(hours, feeders, attribution, rows, pbs_member(p)) for p in pbs_ids}
    by_zone = {
        z: aggregate(hours, feeders, attribution, rows, zone_member(m)) for z, m in zones.items()
    }
    by_grid = {g: aggregate(hours, feeders, attribution, rows, *grid_member(g)) for g in grids}

    def total(hs: list, i: int) -> Decimal:  # type: ignore[type-arg]
        return hs[i].forecast_mw or Decimal(0)

    for i, h in enumerate(hours):
        counted = sorted(s.feeder.id for s in breb[i].sources)
        # each counted feeder-hour appears in exactly one PBS, one Zone and one Grid
        for groups in (by_pbs, by_zone, by_grid):
            ids = sorted(s.feeder.id for g in groups.values() for s in g[i].sources)
            assert ids == counted
            assert sum((total(g, i) for g in groups.values()), Decimal(0)) == total(breb, i)
            assert (
                sum(g[i].total_feeder_count for g in groups.values()) == breb[i].total_feeder_count
            )
        # Zone = sum of its PBS
        for z, members in zones.items():
            assert total(by_zone[z], i) == sum((total(by_pbs[p], i) for p in members), Decimal(0))
            complete = all(by_pbs[p][i].status is not HourStatus.PARTIAL for p in members)
            if by_zone[z][i].status is HourStatus.COMPLETE:
                assert complete
        # an unassigned feeder-hour is in no total
        for f in feeders:
            if (f.id, h) not in attribution:
                assert f.id not in counted
        # BREB is COMPLETE only when every group is not PARTIAL
        if breb[i].status is HourStatus.COMPLETE:
            assert all(g[i].status is not HourStatus.PARTIAL for g in by_pbs.values())
