"""Static guards for forced password change and lockout (no database, no framework).

The behaviour itself is proved by tests/integration/test_password_change_and_lockout.py; these tests make sure
nobody can quietly remove a rule that the integration suite would only catch when PostgreSQL is available.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"


def func_src(path: str, name: str) -> str:
    text = (APP / path).read_text()
    node = next(
        n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name
    )
    return ast.get_source_segment(text, node) or ""


def test_login_locks_the_row_before_verifying_and_registers_failures_only_when_not_locked():
    src = func_src("features/auth/service.py", "login")
    assert src.index("with_for_update=True") < src.index(
        "verify_password("
    )  # serialised, fresh counters
    assert 'reason = "locked"' in src  # the correct password is refused too
    # a failure is registered only for an active, unlocked account with a wrong password
    assert re.search(
        r"if user is not None and user\.is_active and not locked and not password_ok:\s+new_state = after_failure",
        src,
    )
    assert "auth.account_locked" in src and "after_success()" in src
    assert (
        src.count("raise Unauthorized(GENERIC_FAILURE)") == 1
    )  # one public message for every cause


def test_change_password_clears_the_forced_change_and_the_lock_and_ends_sessions():
    src = func_src("features/auth/service.py", "change_password")
    assert "user.must_change_password = False" in src
    assert "after_success()" in src and "revoke_all_refresh_tokens" in src
    assert "must differ from the current password" in src  # the temporary password cannot be reused


def test_admin_created_and_reset_accounts_must_change_their_password():
    create = func_src("features/users/service.py", "create_user")
    assert "must_change_password=True" in create
    reset = func_src("features/users/service.py", "reset_password")
    assert "user.must_change_password = True" in reset and "locked_until" in reset
    assert "revoke_all_refresh_tokens" in reset


def test_unlock_is_scoped_permission_checked_audited_and_leaves_the_password_alone():
    src = func_src("features/users/service.py", "unlock_user")
    assert "_locked_target(db, p, user_id)" in src  # R2: locks, re-validates the actor, then ...
    assert "get_scoped(db, p.scope, user_id, for_update=True)" in func_src(
        "features/users/service.py", "_locked_target"
    )  # ... 404
    assert "unlock_problem(" in src  # same who-may-manage-whom rules
    assert "manage_problem(actor, target, UNLOCK)" in func_src(
        "features/users/rules.py", "unlock_problem"
    )
    assert "user.unlock" in src and "password_hash" not in src
    router = (APP / "features/users/router.py").read_text()
    assert (
        '@router.post("/{user_id}/unlock", response_model=UserOut)' in router
        and "p: ManageUsers" in router
    )


def test_the_first_super_admin_script_does_not_force_a_change_and_seed_users_are_untouched():
    # The operator chose that password themselves; forcing a change would only lock them out of a fresh install.
    assert "must_change_password" not in (ROOT / "scripts/create_superuser.py").read_text()


def test_the_database_columns_match_the_orm_and_the_migration():
    mig = (ROOT / "migrations/versions/0015_password_change_and_lockout.py").read_text()
    assert 'revision = "0015"' in mig and 'down_revision = "0014"' in mig
    assert "%" not in mig.split("branch_labels", 1)[1]
    model = (APP / "features/users/models.py").read_text()
    for col in (
        "must_change_password",
        "failed_login_count",
        "last_failed_login_at",
        "locked_until",
    ):
        assert (
            f"ADD COLUMN {col}" in mig and f"DROP COLUMN {col}" in mig and f"    {col}:" in model
        ), col
    assert (
        "NOT NULL DEFAULT false" in mig and "failed_login_count integer NOT NULL DEFAULT 0" in mig
    )


def test_secrets_never_reach_the_audit_snapshots_or_the_api_output():
    svc = (APP / "features/users/service.py").read_text()
    assert '"password_hash"' in svc and '"failed_login_count"' in svc  # excluded from snapshots
    out = (
        (APP / "features/users/schemas.py")
        .read_text()
        .split("class UserOut", 1)[1]
        .split("class ", 1)[0]
    )
    assert (
        "password_hash" not in out
        and "failed_login_count" not in out
        and "must_change_password" in out
    )


def test_every_lockout_setting_is_documented_and_in_the_example_env():
    cfg = (APP / "config.py").read_text()
    docs = (ROOT.parent / "docs/deployment.md").read_text()
    env = (ROOT.parent / ".env.example").read_text()
    names = re.findall(r"^\s+(lockout_\w+):", cfg, re.M)
    assert len(names) == 4
    for n in names:
        assert n.upper() in docs and n.upper() in env, n
