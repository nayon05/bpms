from pathlib import Path

from app.core.permissions import ROLE_PERMISSIONS, Perm

MIG = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "0019_anomaly_review_permission.py"
)


def test_migration_grants_exactly_the_roles_the_code_grants() -> None:
    text = MIG.read_text()
    assert "'anomalies:review'" in text and "r.name IN ('SUPER_ADMIN', 'PBS_ADMIN')" in text
    granted = sorted(r.value for r, ps in ROLE_PERMISSIONS.items() if Perm.ANOMALIES_REVIEW in ps)
    assert granted == [
        "PBS_ADMIN",
        "REB_ADMIN",
        "REB_OPERATOR",
        "SUPER_ADMIN",
    ]  # the REB roles: seeded by 0039, not by 0019


def test_migration_never_touches_entry_approval_or_history() -> None:
    text = MIG.read_text()
    assert "entries:approve" not in text.split('"""', 2)[2]  # only the docstring may mention it
    assert "%" not in text.replace("percent", "")
