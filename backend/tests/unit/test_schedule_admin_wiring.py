"""Static wiring checks of schedule administration (Task 5). No database or framework is imported: the source is parsed. They prove
the shape that makes the feature safe (authority first, audit with every change, permission per route, seed = code) but NOT
that the SQL/ORM/HTTP behaviour works: that is tests/integration/test_schedules_api.py, which has not been run."""

import ast
import re
from pathlib import Path

from app.core.permissions import ROLE_PERMISSIONS, Perm, RoleName
from scripts import db_grants as g

ROOT = Path(__file__).resolve().parents[2]
FEATURE = ROOT / "app" / "features" / "schedules"
SERVICES = {"service.py": FEATURE / "service.py", "service_tou.py": FEATURE / "service_tou.py"}
ROUTERS = {"router.py": FEATURE / "router.py", "router_tou.py": FEATURE / "router_tou.py"}
WRITE_PREFIXES = (
    "create_",
    "change_",
    "assign_missing",
    "delete_",
    "replace_",
    "activate_",
    "retire_",
    "validate_",
    "add_",
    "revoke_",
)
READ_PREFIXES = ("list_", "get_")

EXPECTED_ROUTES = {
    ("GET", "/schedule-coverage"),
    ("GET", "/operational-schedules"),
    ("POST", "/operational-schedules"),
    ("POST", "/operational-schedules/{schedule_id}/versions"),
    ("GET", "/pbs-operational-assignments"),
    ("POST", "/pbs-operational-assignments"),
    ("POST", "/pbs-operational-assignments/change"),
    ("POST", "/pbs-operational-assignments/assign-missing"),
    ("DELETE", "/pbs-operational-assignments/{assignment_id}"),
    ("GET", "/tou-schedules"),
    ("POST", "/tou-schedules"),
    ("GET", "/tou-schedules/{schedule_id}"),
    ("POST", "/tou-schedules/{schedule_id}/versions"),
    ("GET", "/tou-schedule-versions/{version_id}"),
    ("PUT", "/tou-schedule-versions/{version_id}/bands"),
    ("POST", "/tou-schedule-versions/{version_id}/validate"),
    ("POST", "/tou-schedule-versions/{version_id}/activate"),
    ("POST", "/tou-schedule-versions/{version_id}/retire"),
    ("GET", "/tou-holidays"),
    ("GET", "/tou-holidays/revisions"),
    ("GET", "/tou-holidays/calendar"),
    ("POST", "/tou-holidays"),
    ("POST", "/tou-holidays/{holiday_id}/revoke"),
    ("GET", "/pbs-tou-assignments"),
    ("GET", "/pbs-tou-assignments/history"),
    ("GET", "/pbs-tou-assignments/as-known"),
    ("POST", "/pbs-tou-assignments"),
    ("POST", "/pbs-tou-assignments/change"),
    ("POST", "/pbs-tou-assignments/assign-missing"),
    ("DELETE", "/pbs-tou-assignments/{assignment_id}"),
}


def functions(path: Path) -> list[ast.FunctionDef]:
    return [n for n in ast.parse(path.read_text()).body if isinstance(n, ast.FunctionDef)]


def public(path: Path) -> list[ast.FunctionDef]:
    return [f for f in functions(path) if not f.name.startswith("_")]


def first_call(fn: ast.FunctionDef) -> str | None:
    body = [
        s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
    ]  # skip a docstring
    node = body[0] if body else None
    if (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
    ):
        return f"{ast.unparse(node.value.func.value)}.{node.value.func.attr}"
    return None


# ---- permission seed = code ------------------------------------------------------------------------------------------------------
def test_the_permissions_exist_and_only_the_super_admin_holds_them():
    assert (
        Perm.SCHEDULES_READ.value == "schedules:read"
        and Perm.SCHEDULES_MANAGE.value == "schedules:manage"
    )
    for perm in (Perm.SCHEDULES_READ, Perm.SCHEDULES_MANAGE):
        assert [r for r, ps in ROLE_PERMISSIONS.items() if perm in ps] == [RoleName.SUPER_ADMIN], (
            perm
        )


def test_migration_0024_seeds_exactly_those_permissions_for_the_super_admin_only():
    m = (ROOT / "migrations" / "versions" / "0024_schedule_permissions.py").read_text()
    assert re.search(r'^revision = "0024"', m, re.M) and re.search(
        r'^down_revision = "0023"', m, re.M
    )
    assert "%" not in m
    up, down = m.split("def downgrade()")
    assert set(re.findall(r"'(schedules:\w+)'", up)) == {
        Perm.SCHEDULES_READ.value,
        Perm.SCHEDULES_MANAGE.value,
    }
    assert "WHERE r.name = 'SUPER_ADMIN'" in up and "INSERT INTO role_permissions" in up
    for name in ("PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"):
        assert name not in m
    assert "DELETE FROM role_permissions" in down and "DELETE FROM permissions" in down
    assert down.index("DELETE FROM role_permissions") < down.index(
        "DELETE FROM permissions"
    )  # dependants first


def test_the_frontend_contract_carries_the_new_permissions():
    contract = (ROOT.parent / "frontend" / "src" / "contract" / "generated.ts").read_text()
    assert (
        '"SCHEDULES_READ": "schedules:read"' in contract
        and '"SCHEDULES_MANAGE": "schedules:manage"' in contract
    )


# ---- authority first, audit with every change -------------------------------------------------------------------------------------
def test_every_service_function_starts_with_the_authority_check():
    for label, path in SERVICES.items():
        seen = 0
        for fn in public(path):
            if fn.name.startswith(WRITE_PREFIXES):
                assert first_call(fn) == "rules.require_manage", (
                    f"{label}:{fn.name} must start with rules.require_manage"
                )
            elif fn.name.startswith(READ_PREFIXES):
                assert first_call(fn) == "rules.require_read", (
                    f"{label}:{fn.name} must start with rules.require_read"
                )
            else:
                raise AssertionError(
                    f"{label}:{fn.name} is neither a read nor a write: classify it"
                )
            seen += 1
        assert seen >= 8, label


def test_every_function_that_commits_writes_an_audit_row_first():
    for label, path in SERVICES.items():
        for fn in public(path):
            src = ast.unparse(fn)
            if "db.commit()" in src:
                assert "audit.record(" in src, (
                    f"{label}:{fn.name} changes data without an audit record"
                )
                assert src.index("audit.record(") < src.index("db.commit()"), (
                    f"{label}:{fn.name} commits before auditing"
                )


def test_the_audit_actions_are_the_documented_ones():
    actions = set()
    for path in SERVICES.values():
        actions |= set(re.findall(r'action="([a-z_.]+)"', path.read_text()))
    assert actions == {
        "schedule.create",
        "schedule_version.create",
        "schedule_assignment.create",
        "schedule_assignment.change",
        "schedule_assignment.assign_missing",
        "schedule_assignment.delete",
        "tou.create",
        "tou.version_create",
        "tou.bands_replace",
        "tou.activate",
        "tou.retire",
        "holiday.add",
        "holiday.revoke",
        "tou_assignment.create",
        "tou_assignment.change",
        "tou_assignment.assign_missing",
        "tou_assignment.delete",
    }


def test_nothing_takes_authority_scope_or_today_from_the_caller_or_the_wall_clock_in_the_rules():
    for path in (*SERVICES.values(), FEATURE / "rules.py"):
        text = path.read_text()
        assert "p.pbs_id" not in text and ".scope" not in text, (
            path.name
        )  # administration is global; scope is not consulted
    tree = ast.parse((FEATURE / "rules.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.add(
                (node.module or "").split(".")[0] + "." + (node.module or "").split(".")[1]
                if "." in (node.module or "")
                else node.module
            )
    assert imported <= {"collections.abc", "dataclasses", "datetime", "app.core", "app.shared"}, (
        imported
    )
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            assert node.attr not in {"now", "utcnow", "today"}, (
                "rules.py is pure: 'today' is passed in"
            )


def test_row_locks_only_target_tables_the_runtime_role_may_update():
    pairs = set()
    for label, path in SERVICES.items():
        pairs |= {
            (label, m)
            for m in re.findall(r"db\.get\((\w+),[^)]*with_for_update=True\)", path.read_text())
        }
    table_of = {
        ("service.py", "A"): "pbs_operational_schedule_assignments",
        ("service_tou.py", "A"): "pbs_tou_schedule_assignments",
        ("service_tou.py", "V"): "tou_schedule_versions",
        ("service_tou.py", "TouHolidayEntry"): "tou_holiday_calendar_entries",
    }
    assert pairs == set(table_of), pairs
    for table in table_of.values():
        assert table in g.ROW_LOCKED and g.UPDATE in g.GRANTS[table], table
    repo = (FEATURE / "repository.py").read_text()
    assert repo.count(".with_for_update()") == 3  # pbs, and the two assignment tables
    for locked in ("operational_schedules", "tou_schedules"):
        assert "with_for_update" not in " ".join(
            re.findall(rf"{locked}[^\n]*", repo)
        )  # no UPDATE privilege on the parents


# ---- routes ----------------------------------------------------------------------------------------------------------------------------
def route_table() -> dict[tuple[str, str], tuple[str, set[str]]]:
    out = {}
    for label, path in ROUTERS.items():
        for fn in functions(path):
            for dec in fn.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr in {"get", "post", "put", "delete", "patch"}
                ):
                    ann = {
                        ast.unparse(a.annotation) for a in fn.args.args if a.annotation is not None
                    }
                    out[(dec.func.attr.upper(), ast.literal_eval(dec.args[0]))] = (fn.name, ann)
    return out


def test_the_routes_are_exactly_the_planned_ones():
    assert set(route_table()) == EXPECTED_ROUTES
    names = [fn for fn, _ in route_table().values()]
    assert len(names) == len(set(names))  # unique handler names (the security audit keys on them)


def test_reads_need_the_read_permission_and_every_other_verb_needs_manage():
    for (verb, path), (name, ann) in route_table().items():
        if verb == "GET":
            assert "ReadSchedules" in ann and "ManageSchedules" not in ann, (verb, path)
        else:
            assert "ManageSchedules" in ann and "ReadSchedules" not in ann, (
                verb,
                path,
            )  # incl. the activation dry run


def test_both_routers_are_registered_in_the_application():
    main = (ROOT / "app" / "main.py").read_text()
    for alias, module in (
        ("schedules_router", "app.features.schedules.router"),
        ("schedules_tou_router", "app.features.schedules.router_tou"),
    ):
        assert f"from {module} import router as {alias}" in main
        assert re.search(
            rf"\b{alias}\b[,)]", main.split("for r in")[1] if "for r in" in main else main
        ), alias


def test_the_database_error_translation_knows_the_new_constraints():
    names = (ROOT / "app" / "core" / "db_errors.py").read_text()
    for constraint in (
        "uq_operational_schedule_key",
        "uq_operational_schedule_version",
        "ck_schedule_profile_gate",
        "uq_tou_schedule_key",
        "uq_tou_schedule_version",
        "uq_tou_band_start",
        "uq_tou_holiday_active_date",
        "ex_pbs_schedule_assignment_no_overlap",
        "ex_pbs_tou_assignment_no_overlap",
    ):
        assert constraint in names, constraint


def test_u15_only_tou_assignments_use_the_tou_rule_and_first_means_no_row_of_any_kind():
    """U-15 covers TOU only. The three TOU entry points use the TOU rule; the operational service keeps the original rule; and
    "first assignment" is decided from every row of the PBS (the full history), not from active or current rows."""
    import re
    from pathlib import Path

    base = Path(__file__).resolve().parents[2] / "app/features/schedules"
    tou, op, repo = (
        (base / n).read_text(encoding="utf-8")
        for n in ("service_tou.py", "service.py", "repository.py")
    )
    assert (
        tou.count("rules.check_tou_effective_from(") == 3
        and "rules.check_effective_from(" not in tou
    )
    assert op.count("rules.check_effective_from(") == 3 and "check_tou_effective_from" not in op
    assert (
        tou.count("first_assignment=not existing") == 2
        and tou.count("first_assignment=True") == 1
        and tou.count("existing = repo.tou_assignments_for_pbs(db, body.pbs_id)") == 2
    )
    fn = repo[
        repo.index("def tou_assignments_for_pbs") : repo.index("def pbs_ids_without_tou_assignment")
    ]
    assert (
        re.search(r"where\(A\.pbs_id == pbs_id\)\.order_by", fn)
        and "effective_to" not in fn
        and "effective_from >" not in fn
    )
    missing = repo[
        repo.index("def pbs_ids_without_tou_assignment") : repo.index("def pbs_has_entries")
    ]
    assert (
        "effective_to" not in missing and "effective_from" not in missing
    )  # any row at all counts
    assert (
        "def _require_pbs" in tou
        and "lock_pbs" in tou[tou.index("def _require_pbs") : tou.index("def _require_pbs") + 200]
    )
