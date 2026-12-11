"""B1 (U-5, U-10): static guards for the global grace period: migration 0026, administration, and the entry write path."""

import re
from pathlib import Path

from tests.unit.source_text import squash

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_migration_0026_is_the_next_revision_and_creates_one_global_table_without_pbs_or_schedule_columns():
    m = read("migrations/versions/0026_operational_grace_versions.py")
    assert 'revision = "0026"' in m and 'down_revision = "0025"' in m
    assert "%" not in m.replace("percent", "")  # exec_driver_sql runs the text verbatim
    table = m[m.index("CREATE TABLE operational_grace_versions") : m.index("CREATE FUNCTION")]
    assert (
        "grace_minutes smallint NOT NULL" in table
        and "CHECK (grace_minutes BETWEEN 5 AND 60)" in table
    )
    for forbidden in ("pbs_id", "schedule_id", "schedule_version_id"):
        assert forbidden not in table  # no PBS-specific or schedule-specific override
    assert "UNIQUE (effective_from)" in table and "UNIQUE (version_no)" in table
    assert "VALUES (1, 15, '2000-01-01 00:00:00+00'" in m  # baseline: default 15, always in force


def test_the_trigger_makes_versions_immutable_future_only_chronological_and_cancellable_only_before_they_start():
    m = read("migrations/versions/0026_operational_grace_versions.py")
    fn = m[m.index("CREATE FUNCTION") : m.index("CREATE TRIGGER")]
    assert "TG_OP = 'UPDATE'" in fn and "immutable" in fn
    assert (
        "TG_OP = 'DELETE'" in fn
        and "OLD.version_no = 1 OR OLD.effective_from <= clock_timestamp()" in fn
    )
    assert (
        "NEW.effective_from <= clock_timestamp()" in fn
        and "g.effective_from >= NEW.effective_from" in fn
    )
    assert "BEFORE INSERT OR UPDATE OR DELETE ON operational_grace_versions" in m
    # OLD is only read in the DELETE branch (an INSERT has no OLD)
    assert fn.index("OLD.") > fn.index("TG_OP = 'DELETE'")


def test_the_orm_mirrors_the_table_and_nothing_applies_a_grace_per_pbs_or_schedule():
    orm = read("app/features/operational_schedules/models.py")
    cls = orm[orm.index("class OperationalGraceVersion") :]
    assert '__tablename__ = "operational_grace_versions"' in cls
    for col in (
        "version_no",
        "grace_minutes",
        "effective_from",
        "reason",
        "created_by",
        "created_at",
    ):
        assert f"    {col}:" in cls
    assert "pbs_id" not in cls and "schedule_id" not in cls


def test_grace_administration_is_super_admin_only_audited_and_never_takes_the_clock_or_scope_from_the_client():
    svc = read("app/features/schedules/service_grace.py")
    assert svc.count("rules.require_manage(p)") == 2  # create and cancel
    assert "p.require(Perm.SCHEDULES_READ)" in svc  # the read
    assert 'action="grace_version.create"' in svc and 'action="grace_version.cancel"' in svc
    assert svc.count("db.commit()") == 2 and svc.count("audit.record(") == 2
    assert svc.count("server_now(db)") == 3  # overview, create, cancel: the database clock
    assert "datetime.now" not in svc and "utcnow" not in svc
    assert svc.index("repo.lock_grace_changes(db)") < svc.index(
        "repo.grace_versions(db)", svc.index("def create_version")
    )
    router = read("app/features/schedules/router_grace.py")
    assert (
        router.count("ManageSchedules") >= 3 and router.count("ReadSchedules") >= 2
    )  # import + 1 use each
    schema = read("app/features/schedules/schemas.py")
    body = schema[schema.index("class GraceVersionCreate") : schema.index("class GraceVersionOut")]
    assert 'extra="forbid"' in body and "StrictInt" in body and "AwareDatetime" in body
    assert re.findall(r"^    (\w+):", body, re.M) == [
        "grace_minutes",
        "effective_from",
        "reason",
    ]  # no pbs or schedule field


def test_every_entry_path_resolves_grace_from_the_global_versions_and_none_reads_the_schedule_column_for_lateness():
    entry = squash(read("app/features/data_entry/service.py"))
    assert (
        entry.count(squash("repo.grace_versions(db))")) == 2
        and entry.count(squash("pr.plan_write(")) == 2
    )
    assert "grace_minutes" not in entry
    periods = squash(read("app/features/data_entry/periods.py"))
    assert (
        periods.count(squash("profile_with_grace(")) == 3
    )  # definition + plan_write + describe_day
    assert squash("grace_in_force(grace, period_end_at)") in periods
    op = squash(read("app/features/operational_time/service.py"))
    assert (
        squash("pr.describe_day(profile, day, now, grace,") in op
        and squash("grace_minutes=grace_now") in op
    )
    assert "version.grace_minutes" not in op


def test_the_grace_lock_is_an_advisory_lock_so_the_runtime_role_needs_no_update_privilege():
    repo = read("app/features/schedules/repository.py")
    assert squash("pg_advisory_xact_lock(GRACE_LOCK_KEY)") in squash(repo)
    block = repo[repo.index("# ---- global grace versions") :]
    assert "with_for_update" not in block
    grants = squash(read("scripts/db_grants.py"))
    assert squash('"operational_grace_versions": frozenset({SELECT, INSERT, DELETE})') in grants
