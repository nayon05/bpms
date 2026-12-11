"""Task 6 static wiring: migration 0025, ORM/schema fields, route registration, security shape. No database or framework."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
M25 = (ROOT / "migrations/versions/0025_entry_revision_late_write.py").read_text()
M18 = (ROOT / "migrations/versions/0018_entry_loss_mw.py").read_text()
SERVICE = (ROOT / "app/features/data_entry/service.py").read_text()
SCHEMAS = (ROOT / "app/features/data_entry/schemas.py").read_text()
MODELS = (ROOT / "app/features/data_entry/models.py").read_text()
MAIN = (ROOT / "app/main.py").read_text()


def _fn_sql(src: str, name: str) -> str:
    return src[src.index(f'{name} = """') + len(f'{name} = """') :].split('"""', 1)[0]


def test_migration_0025_chain_and_shape():
    assert re.search(r'^revision = "0025"', M25, re.M) and re.search(
        r'^down_revision = "0024"', M25, re.M
    )
    assert "%" not in M25  # exec_driver_sql: no percent signs
    assert (
        "ADD COLUMN server_received_at timestamptz" in M25
        and "SET DEFAULT clock_timestamp()" in M25
    )
    assert "ADD COLUMN is_late_write boolean NOT NULL DEFAULT false" in M25
    assert (
        "NOT NULL DEFAULT clock_timestamp()" not in M25
    )  # existing revisions must NOT get the migration time
    assert (
        "UPDATE hourly_power_entry_revisions" not in M25
        and "DELETE" not in M25.split("def upgrade")[1].split("def downgrade")[0]
    )


def test_the_revision_trigger_is_0018_plus_exactly_the_late_write_flag():
    new, old = _fn_sql(M25, "_REVISION_FN"), _fn_sql(M18, "_REVISION_FN")
    assert "coalesce(current_setting('bpms.late_write', true), '') = 'on'" in new
    stripped = new.replace(", change_reason, is_late_write)", ", change_reason)").replace(
        ",\n     nullif(current_setting('app.change_reason', true), ''),\n     coalesce(current_setting('bpms.late_write', true), '') = 'on');",
        ",\n     nullif(current_setting('app.change_reason', true), ''));",
    )
    assert stripped == old  # nothing else about the trigger changed
    assert (
        "TG_OP = 'UPDATE' AND NOT (" in new and "OR NEW.loss_mw IS DISTINCT FROM OLD.loss_mw" in new
    )


def test_downgrade_refuses_to_destroy_late_write_evidence_and_restores_0018():
    down = M25.split("def downgrade")[1]
    assert (
        "raise RuntimeError" in down and "is_late_write OR server_received_at IS NOT NULL" in down
    )
    assert (
        down.index("RuntimeError")
        < down.index("_REVISION_FN_0018")
        < down.index("DROP COLUMN is_late_write")
    )


def test_orm_and_response_schemas_carry_the_new_fields():
    for col in ("server_received_at", "is_late_write"):
        assert re.search(rf"^\s+{col}:", MODELS, re.M)
    for field in (
        "period_start_at",
        "period_end_at",
        "operational_date",
        "period_number",
        "schedule_version_id",
        "is_late",
        "late_reason",
        "first_recorded_at",
        "server_received_at",
        "is_late_write",
    ):
        assert re.search(rf"^\s+{field}:", SCHEMAS, re.M), field


def test_clients_cannot_set_lateness_only_a_bounded_reason():
    inputs = SCHEMAS[SCHEMAS.index("class EntryCreate") : SCHEMAS.index("class BulkItemResult")]
    # Task 10 (GATE-1): period_start_at NAMES the period (validated on the PBS's grid by periods.resolve_period); the client still
    # never sets lateness, the end, the number, the version or the first-recorded time
    assert "is_late" not in inputs and "first_recorded_at" not in inputs
    for server_only in (
        "period_end_at",
        "period_number",
        "schedule_version_id",
        "operational_date",
    ):
        assert server_only not in inputs, server_only
    assert "max_length=500" in SCHEMAS and inputs.count("late_reason") >= 3


def test_every_write_path_goes_through_the_one_decision_function():
    tree = ast.parse(SERVICE)
    callers = sorted(
        n.name
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef)
        and any(
            isinstance(c, ast.Call)
            and isinstance(c.func, ast.Attribute)
            and c.func.attr == "plan_write"
            for c in ast.walk(n)
        )
    )
    assert callers == ["_create", "_update_draft"]
    assert (
        "schedule_version_on" in SERVICE and "OperationalScheduleMissing" in SERVICE
    )  # fail closed
    # transitions (submit/approve/correct/lock) get no lateness gate: CORRECT keeps its own mandatory reason
    transition = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "transition"
    )
    assert "plan_write" not in ast.get_source_segment(SERVICE, transition)


def test_the_effective_endpoint_is_registered_authenticated_and_scoped():
    assert "operational_time_router" in MAIN
    router = (ROOT / "app/features/operational_time/router.py").read_text()
    service = (ROOT / "app/features/operational_time/service.py").read_text()
    assert "Perm.ENTRIES_READ" in router and '"/effective"' in router
    assert (
        "restrict_pbs_id" in service and "ensure_visible" in service
    )  # scope from the authenticated user, 404 across PBS
    assert "datetime.now" not in service and "utcnow" not in service


def test_each_public_write_passes_the_clients_reason_to_the_decision():
    tree = ast.parse(SERVICE)
    for name in ("create_entry", "update_entry", "bulk_upsert"):
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
        assert "body.late_reason" in (ast.get_source_segment(SERVICE, fn) or ""), name


def test_d03_is_unconditional_and_a_denied_self_approval_is_audited_outside_the_aborted_request():
    """No setting may switch D-03 off; the denial row is committed on its own (a raise would roll the request back with it)."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "app"
    service = (root / "features/data_entry/service.py").read_text(encoding="utf-8")
    for name in (
        "config.py",
        "features/meta/logic.py",
        "features/meta/schemas.py",
        "features/data_entry/service.py",
    ):
        assert "workflow_require_distinct_approver" not in (root / name).read_text(
            encoding="utf-8"
        ).replace("WORKFLOW_REQUIRE_DISTINCT_APPROVER in .env", "")
    assert "target_approval_require_distinct_user" in (root / "config.py").read_text(
        encoding="utf-8"
    )  # a separate rule, untouched
    assert (
        "except wf.SelfApprovalDenied as denied:" in service
        and "_audit_denied_approval(db, ctx, p.user_id, entry_id, current, denied)" in service
    )
    helper = service[
        service.index("def _audit_denied_approval") : service.index("# ---- workflow transitions")
    ]
    order = [
        helper.index(t)
        for t in ("db.rollback()", "audit.record(", 'action="entry.approve_denied"', "db.commit()")
    ]
    assert order == sorted(order)  # end the transaction, then record, then commit
    assert re.search(
        r"except Exception:.*?db\.rollback\(\).*?log\.warning", helper, re.S
    )  # a failing audit never masks the denial
    start = service.index("def transition(")
    transition = service[start : service.index("    old = _snap(entry)", start)]
    assert (
        "wf.check_actor_rules(body.action, current, p.user_id, entry.submitted_by, entry.updated_by)"
        in transition
    )  # submitter AND last changer
    assert transition.index("_check_version(entry, body.version)") < transition.index(
        "wf.check_actor_rules("
    )
