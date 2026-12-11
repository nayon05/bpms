"""Task 10 stage 10b (migration 0036, GATE-1): the database accepts every allowed profile and checks each entry's period against
the grid of ITS OWN schedule version. Real PostgreSQL (TEST_DATABASE_URL)."""

import pytest
from sqlalchemy import Connection, text

from tests.integration.conftest import Seed, expect_db_error

_VERSION = (
    "INSERT INTO operational_schedule_versions (schedule_id, version_no, timezone, day_start_minute, period_minutes, "
    "period_convention, grace_minutes, late_entry_policy) SELECT id, :n, 'Asia/Dhaka', :ds, :pm, :conv, 15, 'ALLOW_REASON' "
    "FROM operational_schedules WHERE schedule_key = 'STANDARD-60-BEGINNING' RETURNING id"
)
_ENTRY = (
    "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, period_start_at, "
    "period_end_at, operational_date, period_number, schedule_version_id, received_from_grid_mw) VALUES (:a, :f, :p, :d, :h, :u, "
    "CAST(:s AS timestamptz), CAST(:e AS timestamptz), :d, :n, :v, 10) RETURNING id"
)


def _version(
    conn: Connection, no: int, day_start: int, minutes: int, convention: str = "BEGINNING"
) -> int:
    return int(
        conn.execute(
            text(_VERSION), {"n": no, "ds": day_start, "pm": minutes, "conv": convention}
        ).scalar_one()
    )


def _world(seed: Seed) -> dict[str, int]:
    p, f, u = seed.pbs(seed.zone()), seed.feeder(seed.grid()), seed.user()
    return {"p": p, "f": f, "u": u, "a": seed.assignment(f, p, "2026-01-01")}


@pytest.mark.parametrize(
    ("day_start", "minutes", "convention"),
    [
        (0, 30, "BEGINNING"),
        (0, 15, "BEGINNING"),
        (360, 60, "BEGINNING"),
        (1170, 30, "ENDING"),
        (1425, 15, "ENDING"),
        (0, 60, "ENDING"),
    ],
)
def test_every_gate_profile_is_accepted(
    conn: Connection, day_start: int, minutes: int, convention: str
) -> None:
    assert _version(conn, 50, day_start, minutes, convention) > 0


def test_a_30_minute_06_00_period_is_stored_without_a_legacy_hour(
    seed: Seed, conn: Connection
) -> None:
    w, v = _world(seed), _version(conn, 51, 360, 30)
    # operational date 2026-01-15, period 41 = 06:00 + 40 x 30 min = 2026-01-16 02:00 Asia/Dhaka (owned by the 15th)
    row = {
        "a": w["a"],
        "f": w["f"],
        "p": w["p"],
        "u": w["u"],
        "d": "2026-01-15",
        "n": 41,
        "v": v,
        "s": "2026-01-16 02:00+06",
        "e": "2026-01-16 02:30+06",
        "h": None,
    }
    eid = conn.execute(text(_ENTRY), row).scalar_one()
    assert conn.execute(
        text("SELECT entry_hour, period_backfilled FROM hourly_power_entries WHERE id = :i"),
        {"i": eid},
    ).one() == (None, False)
    assert "uq_entry_assignment_period" in expect_db_error(
        conn, _ENTRY, row
    )  # the instant is the identity
    for over, words in (
        ({"h": 20}, "entry_hour has no meaning"),  # a label would mislead here
        ({"s": "2026-01-16 02:15+06", "e": "2026-01-16 02:45+06"}, "not on the grid"),
        ({"e": "2026-01-16 03:00+06"}, "not on the grid"),  # 60 minutes on a 30-minute grid
        (
            {"n": 49, "s": "2026-01-16 06:00+06", "e": "2026-01-16 06:30+06"},
            "outside the operational day",
        ),
        ({"d": "2026-01-16"}, "not on the grid"),
    ):  # another operational date
        assert words in expect_db_error(conn, _ENTRY, {**row, **over}), over


def test_the_standard_grid_still_requires_its_legacy_hour(seed: Seed, conn: Connection) -> None:
    w = _world(seed)
    v = int(
        conn.execute(
            text(
                "SELECT v.id FROM operational_schedule_versions v JOIN operational_schedules s ON s.id = v.schedule_id "
                "WHERE s.schedule_key = 'STANDARD-60-BEGINNING' AND v.version_no = 1"
            )
        ).scalar_one()
    )
    row = {
        "a": w["a"],
        "f": w["f"],
        "p": w["p"],
        "u": w["u"],
        "d": "2026-01-15",
        "n": 8,
        "v": v,
        "s": "2026-01-15 07:00+06",
        "e": "2026-01-15 08:00+06",
        "h": 7,
    }
    conn.execute(text(_ENTRY), row)
    assert "entry_hour must equal" in expect_db_error(
        conn,
        _ENTRY,
        {**row, "h": None, "n": 9, "s": "2026-01-15 08:00+06", "e": "2026-01-15 09:00+06"},
    )


def test_an_ending_profile_on_the_standard_grid_keeps_the_legacy_hour(
    seed: Seed, conn: Connection
) -> None:
    """ENDING changes only the label (GATE-1): the grid, the instants and the legacy hour are the standard ones."""
    w, v = _world(seed), _version(conn, 52, 0, 60, "ENDING")
    row = {
        "a": w["a"],
        "f": w["f"],
        "p": w["p"],
        "u": w["u"],
        "d": "2026-01-15",
        "n": 1,
        "v": v,
        "s": "2026-01-15 00:00+06",
        "e": "2026-01-15 01:00+06",
        "h": 0,
    }
    assert conn.execute(text(_ENTRY), row).scalar_one()


def test_the_downgrade_guard_sees_non_standard_data(seed: Seed, conn: Connection) -> None:
    """0036's downgrade refuses while non-standard versions exist (checked by the same query, without running the downgrade)."""
    _version(conn, 53, 0, 30)
    n = conn.execute(
        text(
            "SELECT count(*) FROM operational_schedule_versions WHERE NOT (timezone = 'Asia/Dhaka' AND "
            "day_start_minute = 0 AND period_minutes = 60 AND period_convention = 'BEGINNING')"
        )
    ).scalar_one()
    assert n >= 1
