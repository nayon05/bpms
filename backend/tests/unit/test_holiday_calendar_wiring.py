"""B5 (U-9): static guards for migration 0027, the revision trigger and the calendar administration."""

import re
from pathlib import Path

from tests.unit.source_text import squash

ROOT = Path(__file__).resolve().parents[2]


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_migration_0027_follows_0026_is_append_only_and_has_no_percent_signs():
    m = read("migrations/versions/0027_holiday_calendar_revisions.py")
    assert 'revision = "0027"' in m and 'down_revision = "0026"' in m
    assert "%" not in m
    table = m[
        m.index("CREATE TABLE tou_holiday_calendar_revisions") : m.index(
            "CREATE TRIGGER trg_holiday_revisions_append_only"
        )
    ]
    for needle in (
        "UNIQUE (revision_no)",
        "UNIQUE (holiday_entry_id, action)",
        "CHECK (action IN ('ADD', 'REVOKE'))",
        "REFERENCES tou_holiday_calendar_entries(id) ON DELETE RESTRICT",
        "retroactive boolean NOT NULL DEFAULT false",
    ):
        assert needle in table, needle
    assert (
        "BEFORE UPDATE OR DELETE ON tou_holiday_calendar_revisions" in m
        and "BEFORE TRUNCATE ON tou_holiday_calendar_revisions" in m
    )
    assert m.count("forbid_modification()") == 2


def test_the_trigger_numbers_revisions_under_a_lock_and_flags_retroactive_changes_in_dhaka_time():
    m = read("migrations/versions/0027_holiday_calendar_revisions.py")
    fn = m[m.index('_FN = """CREATE FUNCTION') : m.index("def upgrade")]
    assert fn.index("pg_advisory_xact_lock(20261205)") < fn.index(
        "max(revision_no)"
    )  # the lock is taken BEFORE the number is read
    assert (
        "TG_OP = 'INSERT'" in fn and "OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL" in fn
    )
    assert fn.index("OLD.") > fn.index("TG_OP = 'INSERT'")  # OLD is not read on the INSERT path
    assert fn.count("(clock_timestamp() AT TIME ZONE 'Asia/Dhaka')::date") == 2
    assert "AFTER INSERT OR UPDATE ON tou_holiday_calendar_entries" in m
    # the existing rows get revisions BEFORE the trigger exists, so none is written twice; entries are only read
    assert m.index("INSERT INTO tou_holiday_calendar_revisions") < m.index(
        "CREATE TRIGGER trg_tou_holidays_revision"
    )
    assert not re.search(r"(UPDATE|DELETE FROM)\s+tou_holiday_calendar_entries", m)


def test_the_orm_mirrors_the_revision_table():
    orm = read("app/features/tou_schedules/models.py")
    cls = orm[orm.index("class TouHolidayRevision") : orm.index("class PbsTouAssignment")]
    assert '__tablename__ = "tou_holiday_calendar_revisions"' in cls
    for col in (
        "revision_no",
        "action",
        "holiday_entry_id",
        "holiday_date",
        "changed_by",
        "changed_at",
        "reason",
        "retroactive",
    ):
        assert f"    {col}:" in cls, col


def test_the_application_never_writes_revisions_and_both_changes_enforce_the_retroactive_rule_and_audit_it():
    svc = squash(read("app/features/schedules/service_tou.py"))
    assert "TouHolidayRevision(" not in svc and "TouHolidayRevision(" not in squash(
        read("app/features/schedules/repository.py")
    )
    add = svc[svc.index(squash("def add_holiday")) : svc.index(squash("def revoke_holiday"))]
    assert squash("cal.retroactive_reason_problem(body.holiday_date, today, body.reason)") in add
    assert (
        squash(
            "if problem:\n        raise rules.CodedInvalid(rules.RETROACTIVE_REASON_REQUIRED, problem)"
        )
        in add
    )
    assert add.index("retroactive_reason_problem") < add.index(
        squash("db.add(obj)")
    )  # refused before anything is written
    assert '"retroactive"' in add and squash("business_today(OPERATIONAL_TIMEZONE)") in add
    rev = svc[svc.index(squash("def revoke_holiday")) : svc.index(squash("def list_revisions"))]
    assert (
        squash('"retroactive": retroactive') in rev
        and squash("business_today(OPERATIONAL_TIMEZONE)") in rev
    )
    assert squash("revoke_reason = body.reason") in rev


def test_the_calendar_endpoints_are_read_only_and_need_schedules_read():
    router = read("app/features/schedules/router_tou.py")
    for path, fn in (
        ('"/tou-holidays/revisions"', "list_tou_holiday_revisions"),
        ('"/tou-holidays/calendar"', "get_tou_holiday_calendar"),
    ):
        block = router[router.index(path) : router.index("\n\n\n", router.index(path))]
        assert "ReadSchedules" in block and "ManageSchedules" not in block and fn in block
    assert "ge=0" in router
    grants = squash(read("scripts/db_grants.py"))
    assert squash('"tou_holiday_calendar_revisions": frozenset({SELECT, INSERT})') in grants
