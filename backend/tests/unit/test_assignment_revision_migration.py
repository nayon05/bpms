from pathlib import Path

MIG = (
    Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0020_assignment_revisions.py"
)


def test_migration_is_append_only_snapshot_and_has_no_percent_signs() -> None:
    s = MIG.read_text()
    assert (
        "FROM feeder_pbs_assignments" in s and "'SNAPSHOT'" in s
    )  # existing rows get one snapshot revision
    assert "forbid_modification()" in s and "BEFORE TRUNCATE" in s  # append-only, incl. TRUNCATE
    assert "AFTER INSERT OR UPDATE OR DELETE ON feeder_pbs_assignments" in s
    assert (
        "REFERENCES" not in s.split("CREATE TABLE", 1)[1].split("))", 1)[0]
    )  # no FK: history survives deletes
    assert "%" not in s


def test_migration_never_rewrites_assignments_or_entries() -> None:
    s = MIG.read_text()
    for forbidden in (
        "UPDATE feeder_pbs_assignments",
        "DELETE FROM feeder_pbs_assignments",
        "hourly_power_entries",
    ):
        assert forbidden not in s.split('"""', 2)[2], forbidden
