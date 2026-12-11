"""B7 (U-12): static guards for migration 0028, the history trigger and the services that feed it."""

import re
from pathlib import Path

from tests.unit.source_text import squash

ROOT = Path(__file__).resolve().parents[2]


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_migration_0028_follows_0027_is_append_only_has_no_fk_to_the_assignment_and_no_percent_signs():
    m = read("migrations/versions/0028_tou_assignment_history.py")
    assert 'revision = "0028"' in m and 'down_revision = "0027"' in m and "%" not in m
    table = m[m.index("CREATE TABLE pbs_tou_assignment_history") : m.index("CREATE INDEX")]
    assert "REFERENCES" not in table  # a cancelled assignment must keep its history
    assert (
        "CHECK (event IN ('SNAPSHOT', 'CREATED', 'ENDED', 'MODIFIED', 'CANCELLED'))" in table
        and "UNIQUE (assignment_id, revision_no)" in table
    )
    assert (
        m.count("forbid_modification()") == 2
        and "BEFORE TRUNCATE ON pbs_tou_assignment_history" in m
    )
    assert m.index("INSERT INTO pbs_tou_assignment_history") < m.index(
        "CREATE TRIGGER trg_tou_assignments_history"
    )
    assert not re.search(r"(UPDATE|DELETE FROM)\s+pbs_tou_schedule_assignments", m)


def test_the_trigger_names_the_event_takes_the_actor_from_the_service_and_never_reads_old_on_insert():
    m = read("migrations/versions/0028_tou_assignment_history.py")
    fn = m[m.index('_FN = """CREATE FUNCTION') : m.index("def upgrade")]
    for event in ("'CANCELLED'", "'CREATED'", "'ENDED'", "'MODIFIED'"):
        assert event in fn
    assert (
        "current_setting('bpms.assign_actor', true)" in fn
        and "current_setting('bpms.assign_reason', true)" in fn
    )
    assert fn.index("coalesce(nullif(current_setting('bpms.assign_actor'") < fn.index(
        "INSERT INTO pbs_tou_assignment_history"
    )
    assert fn.index("pg_advisory_xact_lock(20261206)") < fn.index("max(revision_no)")
    assert fn.index("OLD.") > fn.index("TG_OP = 'DELETE'")  # OLD is first read on the DELETE branch
    ended = (
        "IF NEW.pbs_id = OLD.pbs_id AND NEW.tou_schedule_version_id = OLD.tou_schedule_version_id\n"
        "         AND NEW.effective_from = OLD.effective_from AND OLD.effective_to IS NULL AND NEW.effective_to IS NOT NULL THEN\n"
        "        v_event := 'ENDED';"
    )
    assert ended in fn  # ENDED = only an open end date was set; anything else is MODIFIED
    assert "ELSE\n        v_event := 'MODIFIED';" in fn
    assert "AFTER INSERT OR UPDATE OR DELETE ON pbs_tou_schedule_assignments" in m
    assert (
        "RETURN NEW;" in fn[: fn.index("v_prev := OLD.effective_to; v_who := NEW.updated_by")]
    )  # a touch (no real change) writes nothing


def test_the_orm_mirrors_the_history_table_and_the_application_never_writes_it():
    orm = read("app/features/tou_schedules/models.py")
    cls = orm[orm.index("class PbsTouAssignmentHistory") : orm.index("class PbsTouAssignment(")]
    assert '__tablename__ = "pbs_tou_assignment_history"' in cls
    for col in (
        "assignment_id",
        "revision_no",
        "event",
        "pbs_id",
        "tou_schedule_version_id",
        "effective_from",
        "effective_to",
        "previous_effective_to",
        "recorded_at",
        "changed_by",
        "reason",
    ):
        assert f"    {col}:" in cls, col
    for rel in ("app/features/schedules/service_tou.py", "app/features/schedules/repository.py"):
        assert "PbsTouAssignmentHistory(" not in read(rel)


def test_every_assignment_mutation_sets_the_actor_and_reason_before_it_touches_the_row():
    """Autoflush: a statement run after a pending change flushes it first, so the trigger would not see the settings."""
    svc = squash(read("app/features/schedules/service_tou.py"))

    def body(name: str, nxt: str) -> str:
        return svc[svc.index(squash(f"def {name}(")) : svc.index(squash(f"def {nxt}("))]

    def before(block: str, first: str, then: str) -> bool:
        return block.index(squash(first)) < block.index(squash(then))

    context = "repo.set_assignment_context(db, p.user_id, body.reason)"
    assert before(body("create_assignment", "change_assignment"), context, "db.add(obj)")
    assert before(
        body("change_assignment", "assign_missing"), context, "current.effective_to = plan.close_to"
    )
    assert before(body("assign_missing", "delete_assignment"), context, "db.add(obj)")
    delete = svc[svc.index(squash("def delete_assignment(")) :]
    assert before(delete, "repo.set_assignment_context(db, p.user_id, reason)", "db.delete(obj)")
    helper = read("app/features/schedules/repository.py")
    assert (
        "set_config('bpms.assign_actor', :a, true)" in helper
        and "set_config('bpms.assign_reason', :r, true)" in helper
    )


def test_cancelling_needs_a_reason_and_the_history_endpoints_are_read_only():
    router = read("app/features/schedules/router_tou.py")
    delete = router[router.index('@router.delete("/pbs-tou-assignments/{assignment_id}"') :]
    assert (
        "Query(min_length=3, max_length=500)" in delete
        and "service.delete_assignment(db, ctx, p, assignment_id, reason)" in delete
    )
    for path in ('"/pbs-tou-assignments/history"', '"/pbs-tou-assignments/as-known"'):
        block = router[router.index(path) : router.index("\n\n\n", router.index(path))]
        assert "ReadSchedules" in block and "ManageSchedules" not in block
    assert "AwareDatetime" in router  # a timezone is mandatory for "as known at"
    assert squash('"pbs_tou_assignment_history": frozenset({SELECT, INSERT})') in squash(
        read("scripts/db_grants.py")
    )
