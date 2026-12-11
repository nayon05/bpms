"""Pure rules of schedule administration (no database, no framework): authority, supported profile, effective-dated assignment
rules, change planning, TOU band structure/coverage and version lifecycle. Band ranges are FIXTURES, not business values."""

from datetime import date, timedelta

import pytest

from app.core.exceptions import Forbidden, Invalid
from app.core.permissions import Perm, Principal, RoleName, resolve_scope
from app.features.schedules import rules
from app.features.schedules.rules import BandSpec, CodedConflict, CodedInvalid, Span
from app.shared.operational_time import STANDARD_PROFILE
from app.shared.tou import DayType, TouCategory

N, H = DayType.NORMAL, DayType.HOLIDAY
PEAK, OFF, SUPER = TouCategory.PEAK, TouCategory.OFF_PEAK, TouCategory.SUPER_OFF_PEAK
TODAY = date(2026, 3, 10)
D = date


def principal(roles: set[str], perms: set[Perm]) -> Principal:
    return Principal(
        1,
        "u@example.test",
        None,
        frozenset(roles),
        frozenset(p.value for p in perms),
        resolve_scope(roles, None),
    )


def code_of(exc_info) -> str:  # type: ignore[no-untyped-def]
    return exc_info.value.code


# ---- authority: permission AND the SUPER_ADMIN role ------------------------------------------------------------------------------
def test_super_admin_with_the_permission_may_manage_and_read():
    sa = principal({RoleName.SUPER_ADMIN.value}, {Perm.SCHEDULES_MANAGE, Perm.SCHEDULES_READ})
    rules.require_manage(sa)
    rules.require_read(sa)


def test_a_custom_role_holding_schedules_manage_is_still_refused():
    custom = principal({"CUSTOM_SCHEDULER"}, {Perm.SCHEDULES_MANAGE, Perm.SCHEDULES_READ})
    with pytest.raises(Forbidden):
        rules.require_manage(custom)
    with pytest.raises(Forbidden):
        rules.require_read(
            custom
        )  # R1 (0039): schedules:read is Super Admin reserved, so a custom role cannot read either
    for role in (
        RoleName.PBS_ADMIN,
        RoleName.PBS_OPERATOR,
        RoleName.PBS_REPORT_VIEWER,
    ):  # even if a permission were granted by mistake
        with pytest.raises(Forbidden):
            rules.require_manage(principal({role.value}, {Perm.SCHEDULES_MANAGE}))


def test_the_permission_is_also_required_for_the_super_admin():
    with pytest.raises(Forbidden):
        rules.require_manage(principal({RoleName.SUPER_ADMIN.value}, set()))
    with pytest.raises(Forbidden):
        rules.require_read(principal({RoleName.SUPER_ADMIN.value}, set()))
    with pytest.raises(Forbidden):
        rules.require_manage(
            principal({RoleName.SUPER_ADMIN.value}, {Perm.SCHEDULES_READ})
        )  # read is not manage


def test_reading_needs_exactly_the_read_permission():
    rules.require_read(
        principal({RoleName.SUPER_ADMIN.value}, {Perm.SCHEDULES_READ})
    )  # read-only is enough to read ...
    with pytest.raises(Forbidden):
        rules.require_read(
            principal({RoleName.SUPER_ADMIN.value}, {Perm.SCHEDULES_MANAGE})
        )  # ... and manage alone does not imply it
    with pytest.raises(Forbidden):
        rules.require_manage(principal({RoleName.SUPER_ADMIN.value}, {Perm.SCHEDULES_READ}))


# ---- operational profile ---------------------------------------------------------------------------------------------------------------
APPROVED = dict(
    timezone="Asia/Dhaka",
    day_start="00:00",
    period_minutes=60,
    period_convention="BEGINNING",
    grace_minutes=15,
    late_entry_policy="ALLOW_REASON",
)


def test_the_approved_profile_builds_the_standard_profile():
    assert rules.build_profile(**APPROVED) == STANDARD_PROFILE
    assert rules.day_start_minute(STANDARD_PROFILE) == 0


@pytest.mark.parametrize(
    "override",
    [
        {"day_start": "06:00"},
        {"period_minutes": 30},
        {"period_minutes": 15},
        {"period_convention": "ENDING"},
        {"day_start": "19:30", "period_minutes": 30},
        {"day_start": "06:45", "period_minutes": 15, "period_convention": "ENDING"},
    ],
)
def test_gate_1_profiles_are_accepted(override):
    p = rules.build_profile(**{**APPROVED, **override})
    assert p.timezone == "Asia/Dhaka" and p.grace_minutes == 15


@pytest.mark.parametrize(
    "override",
    [
        {"timezone": "UTC"},
        {"day_start": "19:30"},
        {"day_start": "xx"},
        {"day_start": "24:00"},
        {"day_start": "0000"},
        {"period_minutes": 45},
        {"period_minutes": 120},
        {"day_start": "06:15", "period_minutes": 30},
        {"period_convention": "WHATEVER"},
        {"grace_minutes": 10},
        {"grace_minutes": 5},
        {"grace_minutes": 60},
        {"grace_minutes": 0},  # B1: grace is global; a schedule keeps 15
        {"late_entry_policy": "ALLOW"},
        {"late_entry_policy": "BLOCK"},
    ],
)
def test_anything_else_is_profile_not_supported_and_lists_what_is_supported(override):
    with pytest.raises(CodedInvalid) as e:
        rules.build_profile(**{**APPROVED, **override})
    assert code_of(e) == rules.PROFILE_NOT_SUPPORTED and e.value.status_code == 422
    assert "Supported profile" in e.value.message and "grace_minutes 15" in e.value.message
    if override.get("grace_minutes") in (5, 10, 60):
        assert "configured globally" in e.value.message


# ---- when an assignment may start ----------------------------------------------------------------------------------------------------
def start_ok(effective_from, **kw):
    base = dict(first_assignment=False, has_entries=False, earliest_feeder_date=None)
    rules.check_effective_from(effective_from, TODAY, **{**base, **kw})


def test_a_new_assignment_must_start_after_today():
    start_ok(TODAY + timedelta(days=1))  # tomorrow is allowed
    for day in (TODAY, TODAY - timedelta(days=1), D(2020, 1, 1)):
        with pytest.raises(CodedConflict) as e:
            start_ok(day)
        assert code_of(e) == rules.ASSIGNMENT_BACKDATED and e.value.status_code == 409


def test_the_first_assignment_of_a_pbs_without_entries_may_start_from_its_earliest_feeder_date():
    kw = dict(first_assignment=True, has_entries=False, earliest_feeder_date=D(2026, 1, 15))
    start_ok(D(2026, 1, 15), **kw)  # the floor itself
    start_ok(D(2026, 3, 10), **kw)  # today, still within the exception
    with pytest.raises(CodedConflict):
        start_ok(D(2026, 1, 14), **kw)  # never earlier than the floor


def test_no_backdating_exception_when_the_pbs_has_entries_is_not_first_or_has_no_feeders():
    floor = D(2026, 1, 15)
    for kw in (
        dict(
            first_assignment=True, has_entries=True, earliest_feeder_date=floor
        ),  # OPERATIONAL schedules: no exception (U-15 covers TOU only)
        dict(first_assignment=False, has_entries=False, earliest_feeder_date=floor),
        dict(first_assignment=True, has_entries=False, earliest_feeder_date=None),
    ):
        with pytest.raises(CodedConflict) as e:
            start_ok(D(2026, 2, 1), **kw)
        assert code_of(e) == rules.ASSIGNMENT_BACKDATED


# ---- overlap (inclusive dates) ---------------------------------------------------------------------------------------------------------
Q1 = Span(1, 10, D(2026, 1, 1), D(2026, 3, 31))
Q2 = Span(2, 20, D(2026, 4, 1), None)


def test_adjacent_periods_are_allowed_and_a_shared_day_is_an_overlap():
    rules.check_range_free([Q1], D(2026, 4, 1), D(2026, 6, 30))  # starts the day after Q1 ends
    with pytest.raises(CodedConflict) as e:
        rules.check_range_free([Q1], D(2026, 3, 31), D(2026, 6, 30))  # shares 31 March (inclusive)
    assert code_of(e) == rules.ASSIGNMENT_OVERLAP
    with pytest.raises(CodedConflict):
        rules.check_range_free([Q2], D(2030, 1, 1), None)  # open-ended blocks everything after it
    rules.check_range_free([Q1], D(2026, 5, 1), None)  # a gap before the new period is fine
    rules.check_range_free(
        [Q2], D(2026, 1, 1), D(2026, 3, 31)
    )  # a new period ending the day BEFORE an existing one starts


def test_a_reversed_range_is_invalid():
    with pytest.raises(Invalid):
        rules.check_range_free([], D(2026, 5, 2), D(2026, 5, 1))
    rules.check_range_free([], D(2026, 5, 1), D(2026, 5, 1))  # one day is a valid range


# ---- change plan -------------------------------------------------------------------------------------------------------------------------
def test_a_change_ends_the_covering_assignment_the_day_before_and_opens_a_new_one():
    plan = rules.plan_change([Q2], 30, D(2026, 6, 1))
    assert (plan.close_id, plan.close_to, plan.new_from) == (2, D(2026, 5, 31), D(2026, 6, 1))
    closed = Span(
        3, 10, D(2026, 1, 1), D(2026, 12, 31)
    )  # a closed assignment that still covers the change date
    assert rules.plan_change([closed], 30, D(2026, 6, 1)).close_to == D(2026, 5, 31)


def test_a_change_without_a_covering_assignment_only_opens_a_new_one():
    assert rules.plan_change([], 30, D(2026, 6, 1)) == rules.ChangePlan(None, None, D(2026, 6, 1))
    assert (
        rules.plan_change([Q1], 30, D(2026, 6, 1)).close_id is None
    )  # Q1 ended in March: a gap, nothing to close
    adjacent = Span(
        4, 10, D(2026, 1, 1), D(2026, 5, 31)
    )  # ends exactly the day before: nothing to close
    assert rules.plan_change([adjacent], 30, D(2026, 6, 1)).close_id is None


def test_a_change_to_the_version_already_in_use_is_nothing_to_change():
    with pytest.raises(CodedConflict) as e:
        rules.plan_change([Q2], 20, D(2026, 6, 1))
    assert code_of(e) == rules.NOTHING_TO_CHANGE


def test_a_change_cannot_replace_an_assignment_that_starts_on_or_after_the_date():
    for new_from in (D(2026, 4, 1), D(2026, 3, 1)):
        with pytest.raises(CodedConflict) as e:
            rules.plan_change([Q1, Q2], 30, new_from)
        assert code_of(e) == rules.ASSIGNMENT_OVERLAP


# ---- deletion --------------------------------------------------------------------------------------------------------------------------------
def test_only_an_assignment_that_has_not_started_can_be_deleted():
    rules.check_deletable(Span(5, 10, TODAY + timedelta(days=1), None), TODAY)
    for start in (TODAY, TODAY - timedelta(days=1)):
        with pytest.raises(CodedConflict) as e:
            rules.check_deletable(Span(5, 10, start, None), TODAY)
        assert code_of(e) == rules.SCHEDULE_IN_USE


# ---- TOU bands --------------------------------------------------------------------------------------------------------------------------------
def full_normal() -> list[BandSpec]:  # FIXTURE
    return [BandSpec(N, SUPER, 1380, 420), BandSpec(N, OFF, 360, 660), BandSpec(N, PEAK, 1020, 360)]


def test_band_structure_is_checked_but_a_draft_may_be_incomplete():
    assert len(rules.build_bands([BandSpec(N, PEAK, 0, 60)])) == 1  # incomplete: allowed in a DRAFT
    assert rules.build_bands([]) == ()
    for bad in (
        BandSpec(N, PEAK, 1440, 60),
        BandSpec(N, PEAK, 0, 0),
        BandSpec(N, PEAK, -1, 60),
        BandSpec(N, PEAK, 0, 1441),
    ):
        with pytest.raises(CodedInvalid) as e:
            rules.build_bands([bad])
        assert code_of(e) == rules.TOU_COVERAGE_INVALID


def test_two_bands_of_a_day_type_cannot_start_at_the_same_minute():
    with pytest.raises(CodedInvalid) as e:
        rules.build_bands([BandSpec(N, PEAK, 60, 30), BandSpec(N, OFF, 60, 90)])
    assert "start at minute 60" in e.value.message
    rules.build_bands(
        [BandSpec(N, PEAK, 60, 30), BandSpec(H, OFF, 60, 90)]
    )  # different day types may share a start


def test_activation_needs_the_day_covered_exactly_once_and_names_the_problems():
    rules.require_covered(rules.build_bands(full_normal()))  # midnight-crossing band included
    rules.require_covered(rules.build_bands([BandSpec(N, PEAK, 0, 1440)]))
    cases = {
        "gap": full_normal()[:2],
        "overlap": full_normal() + [BandSpec(N, PEAK, 1000, 60)],
        "no bands": [],
        "holiday only": [BandSpec(H, PEAK, 0, 1440)],
        "partial holiday": full_normal() + [BandSpec(H, PEAK, 0, 720)],
    }
    for name, specs in cases.items():
        with pytest.raises(CodedInvalid) as e:
            rules.require_covered(rules.build_bands(specs))
        assert code_of(e) == rules.TOU_COVERAGE_INVALID and e.value.status_code == 422, name
    with pytest.raises(CodedInvalid) as e:
        rules.require_covered(rules.build_bands(full_normal()[:2]))
    assert "GAP NORMAL minutes 1020-1380" in e.value.message


def test_problems_are_reported_as_plain_dicts_for_the_dry_run():
    bands = rules.build_bands(full_normal()[:2])
    assert rules.problems_as_dicts(bands) == [
        {"kind": "GAP", "day_type": "NORMAL", "from_minute": 1020, "to_minute": 1380}
    ]
    assert rules.problems_as_dicts(rules.build_bands(full_normal())) == []
    assert rules.problems_as_dicts(()) == [
        {"kind": "MISSING_NORMAL", "day_type": "NORMAL", "from_minute": None, "to_minute": None}
    ]


# ---- lifecycle -----------------------------------------------------------------------------------------------------------------------------
def test_version_lifecycle_rules():
    rules.require_draft("DRAFT")
    rules.require_activatable("DRAFT")
    rules.require_retirable("ACTIVE")
    rules.require_active_for_assignment("ACTIVE")
    for status in ("ACTIVE", "RETIRED"):
        for check, code in (
            (rules.require_draft, rules.TOU_VERSION_NOT_DRAFT),
            (rules.require_activatable, rules.TOU_VERSION_NOT_DRAFT),
        ):
            with pytest.raises(CodedConflict) as e:
                check(status)
            assert code_of(e) == code
    for status in ("DRAFT", "RETIRED"):
        with pytest.raises(CodedConflict) as e:
            rules.require_retirable(status)
        assert code_of(e) == rules.TOU_VERSION_NOT_ACTIVE
        with pytest.raises(CodedConflict) as e:
            rules.require_active_for_assignment(status)
        assert code_of(e) == rules.TOU_VERSION_NOT_ACTIVE


def test_the_api_error_codes_are_pinned():
    # Part of the API contract: renaming one is a breaking change for clients.
    assert {
        rules.PROFILE_NOT_SUPPORTED,
        rules.ASSIGNMENT_BACKDATED,
        rules.ASSIGNMENT_OVERLAP,
        rules.SCHEDULE_IN_USE,
        rules.NOTHING_TO_CHANGE,
        rules.TOU_COVERAGE_INVALID,
        rules.TOU_VERSION_NOT_ACTIVE,
        rules.TOU_VERSION_NOT_DRAFT,
        rules.HOLIDAY_EXISTS,
        rules.HOLIDAY_ALREADY_REVOKED,
    } == {
        "profile_not_supported",
        "assignment_backdated",
        "assignment_overlap",
        "schedule_in_use",
        "nothing_to_change",
        "tou_coverage_invalid",
        "tou_version_not_active",
        "tou_version_not_draft",
        "holiday_exists",
        "holiday_already_revoked",
    }


def test_coded_errors_carry_their_http_status_and_code():
    c, i = CodedConflict("a_code", "m"), CodedInvalid("b_code", "m")
    assert (c.status_code, c.code, i.status_code, i.code) == (409, "a_code", 422, "b_code")


# ---- U-15: the first TOU assignment may start today, even when the PBS has entries -------------------------------------------------
def tou_ok(effective_from, **kw):
    base = dict(first_assignment=False, has_entries=False, earliest_feeder_date=None)
    rules.check_tou_effective_from(effective_from, TODAY, **{**base, **kw})


def test_the_first_tou_assignment_may_start_today_or_later_even_when_the_pbs_has_entries():
    kw = dict(first_assignment=True, has_entries=True, earliest_feeder_date=D(2026, 1, 15))
    tou_ok(TODAY, **kw)  # today, with historical entries: the U-15 case
    tou_ok(TODAY + timedelta(days=1), **kw)  # future
    tou_ok(TODAY + timedelta(days=400), **kw)


def test_a_first_tou_assignment_still_cannot_start_in_the_past_when_the_pbs_has_entries():
    kw = dict(first_assignment=True, has_entries=True, earliest_feeder_date=D(2026, 1, 15))
    for day in (TODAY - timedelta(days=1), D(2026, 1, 15), D(2020, 1, 1)):
        with pytest.raises(CodedConflict) as e:
            tou_ok(day, **kw)
        assert code_of(e) == rules.ASSIGNMENT_BACKDATED and e.value.status_code == 409


def test_a_tou_assignment_of_a_pbs_with_any_earlier_assignment_must_start_after_today():
    kw = dict(first_assignment=False, has_entries=True, earliest_feeder_date=D(2026, 1, 15))
    tou_ok(TODAY + timedelta(days=1), **kw)
    for day in (TODAY, TODAY - timedelta(days=1)):  # "today" is the first-assignment privilege only
        with pytest.raises(CodedConflict):
            tou_ok(day, **kw)


def test_the_existing_backdating_exception_for_a_first_tou_assignment_without_entries_is_kept():
    kw = dict(first_assignment=True, has_entries=False, earliest_feeder_date=D(2026, 1, 15))
    tou_ok(D(2026, 1, 15), **kw)
    with pytest.raises(CodedConflict):
        tou_ok(D(2026, 1, 14), **kw)


def test_the_operational_rule_is_unchanged_a_first_assignment_with_entries_still_cannot_start_today():
    with pytest.raises(CodedConflict):
        start_ok(
            TODAY, first_assignment=True, has_entries=True, earliest_feeder_date=D(2026, 1, 15)
        )
    with pytest.raises(CodedConflict):
        start_ok(TODAY, first_assignment=True, has_entries=False, earliest_feeder_date=None)
