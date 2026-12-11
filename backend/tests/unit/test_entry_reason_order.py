"""Static guard for a bug that only a real database showed: the change reason must be set BEFORE the
entry is modified, because the Session autoflushes before running any statement and the revision
trigger reads the reason at that moment. (Behaviour itself is covered by test_entries_api.)"""

import ast
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[2] / "app/features/data_entry/service.py").read_text()


def _transition() -> ast.FunctionDef:
    tree = ast.parse(SOURCE)
    return next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "transition"
    )


def _first_entry_mutation(fn: ast.FunctionDef) -> int:
    lines = []
    for node in ast.walk(fn):
        targets = (
            node.targets
            if isinstance(node, ast.Assign)
            else [node.target]
            if isinstance(node, ast.AugAssign)
            else []
        )
        for t in targets:
            for sub in ast.walk(t):
                if (
                    isinstance(sub, ast.Attribute)
                    and isinstance(sub.value, ast.Name)
                    and sub.value.id == "entry"
                ):
                    lines.append(node.lineno)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "setattr"
        ):
            lines.append(node.lineno)
    return min(lines)


def test_reason_is_set_before_the_first_change_to_the_entry():
    fn = _transition()
    calls = [
        n.lineno
        for n in ast.walk(fn)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_set_reason"
    ]
    assert len(calls) == 1
    assert calls[0] < _first_entry_mutation(fn)


def test_no_other_function_sets_the_reason_after_mutating():
    tree = ast.parse(SOURCE)
    users = [
        n.name
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef)
        and any(
            isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_set_reason"
            for c in ast.walk(n)
        )
        and n.name != "_set_reason"
    ]
    assert users == ["transition"]  # a new caller must be reviewed for the same ordering rule


# ---- Task 6: the late-write context (reason + flag) follows the same ordering rule, and one clock serves a whole request -----


def _fn(name: str) -> ast.FunctionDef:
    return next(
        n for n in ast.walk(ast.parse(SOURCE)) if isinstance(n, ast.FunctionDef) and n.name == name
    )


def _call_lines(fn: ast.FunctionDef, callee: str) -> list[int]:
    return [
        n.lineno
        for n in ast.walk(fn)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == callee
    ]


def test_update_draft_sets_the_write_context_before_changing_the_entry():
    fn = _fn("_update_draft")
    calls = _call_lines(fn, "_set_write_context")
    assert len(calls) == 1 and calls[0] < _first_entry_mutation(fn)
    # ... and the lateness decision comes first (a refused write must not have touched anything)
    assert _call_lines(fn, "plan_write") or any(
        isinstance(n, ast.Attribute) and n.attr == "plan_write" for n in ast.walk(fn)
    )


def test_create_sets_the_write_context_before_the_entry_object_exists():
    fn = _fn("_create")
    calls = _call_lines(fn, "_set_write_context")
    construct = [
        n.lineno
        for n in ast.walk(fn)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "E"
    ]
    adds = [
        n.lineno
        for n in ast.walk(fn)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "add"
    ]
    assert len(calls) == 1 and len(construct) == 1 and adds
    assert calls[0] < construct[0] < min(adds)


def test_only_the_value_writing_paths_set_the_write_context():
    tree = ast.parse(SOURCE)
    users = sorted(
        n.name
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef)
        and n.name != "_set_write_context"
        and _call_lines(n, "_set_write_context")
    )
    assert users == [
        "_create",
        "_update_draft",
    ]  # a new caller must be reviewed for the same ordering rule


def test_the_server_clock_is_read_once_per_request_never_per_item():
    tree = ast.parse(SOURCE)
    readers = sorted(
        n.name
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef)
        and n.name != "server_now"
        and _call_lines(n, "server_now")
    )
    assert readers == [
        "bulk_upsert",
        "create_entry",
        "entry_summary",  # HE-1: read-only, one clock for every PBS of the summary
        "update_entry",
    ]  # the helpers receive `now`; they never read a clock
    for name in ("bulk_upsert", "entry_summary"):
        fn = _fn(name)
        assert len(_call_lines(fn, "server_now")) == 1, name
        loop_lines = {
            n.lineno
            for loop in ast.walk(fn)
            if isinstance(loop, ast.For | ast.comprehension)
            for n in ast.walk(loop)
            if hasattr(n, "lineno")
        }
        assert _call_lines(fn, "server_now")[0] not in loop_lines, name


def test_the_old_date_only_rule_is_gone_and_no_wall_clock_is_read_in_the_service():
    assert "_check_date" not in SOURCE and "business_today" not in SOURCE
    assert "datetime.now" not in SOURCE and "utcnow" not in SOURCE and "date.today" not in SOURCE
