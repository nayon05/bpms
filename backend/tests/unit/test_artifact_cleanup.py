"""Orphaned model-file cleanup: the planning rules (pure) and the filesystem helpers (on real temporary directories)."""

import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.jobs.retention import MIN_ORPHAN_ARTIFACT_DAYS
from app.jobs.states import ArtifactIntegrityError
from app.ml.artifact_cleanup import (
    ARTIFACT_NAME,
    MAX_DELETIONS_PER_RUN,
    MIN_ORPHAN_DAYS,
    FileInfo,
    delete_orphans,
    plan_cleanup,
    scan_artifacts,
)

NOW = datetime(2026, 11, 7, 12, 0, tzinfo=UTC)
GRACE = 14
HEX = "0123456789abcdef" * 2


def name(i: int, ext: str = "json") -> str:
    return f"model_{i:032x}.{ext}"


def info(rel: str, age_days: float = 30, size: int = 100) -> FileInfo:
    return FileInfo(rel, NOW - timedelta(days=age_days), size)


# ----------------------------------------------------------------------------------------------------- planning


def test_a_referenced_file_is_always_kept_however_old():
    f = info(f"1/2/{name(1)}", age_days=900)
    plan = plan_cleanup([f], {f.relative}, NOW, GRACE)
    assert plan.orphans == () and plan.orphans_total == 0 and plan.refused is None


def test_an_unreferenced_old_file_is_an_orphan_and_a_young_one_is_protected():
    keep = info(f"1/2/{name(1)}")
    old, young = info(f"1/2/{name(2)}", age_days=20), info(f"1/2/{name(3)}", age_days=2)
    plan = plan_cleanup([keep, old, young], {keep.relative}, NOW, GRACE)
    assert (
        plan.orphans == (old,)
        and plan.orphans_total == 1
        and plan.protected_recent == 1
        and plan.orphan_bytes == 100
    )


def test_the_grace_boundary_is_inclusive_to_the_second():
    exactly = FileInfo(f"a/{name(2)}", NOW - timedelta(days=GRACE), 1)
    just_short = FileInfo(f"a/{name(3)}", NOW - timedelta(days=GRACE) + timedelta(seconds=1), 1)
    ref = info(f"a/{name(1)}")
    plan = plan_cleanup([ref, exactly, just_short], {ref.relative}, NOW, GRACE)
    assert plan.orphans == (exactly,) and plan.protected_recent == 1


def test_leftover_temp_files_are_orphans_once_old_enough_but_never_a_reference():
    ref = info(f"a/{name(1)}")
    tmp_old, tmp_new = info(f"a/{name(2, 'joblib.tmp')}", 30), info(f"a/{name(3, 'json.tmp')}", 1)
    plan = plan_cleanup([ref, tmp_old, tmp_new], {ref.relative}, NOW, GRACE)
    assert plan.orphans == (tmp_old,) and plan.protected_recent == 1


def test_only_names_this_system_generates_are_ever_considered():
    ref = info(f"a/{name(1)}")
    strangers = [
        info("a/README.txt"),
        info("a/model_ABCDEF.json"),
        info(f"a/{name(2).upper()}"),
        info("a/notes.json"),
        info(f"a/{name(3)}.bak"),
        info(f"a/x{name(4)}"),
        info("model.joblib"),
    ]
    plan = plan_cleanup([ref, *strangers], {ref.relative}, NOW, GRACE)
    assert plan.orphans == () and plan.orphans_total == 0


def test_windows_style_references_still_match():
    f = info(f"1/2/{name(1)}")
    assert plan_cleanup([f], {f.relative.replace("/", "\\")}, NOW, GRACE).orphans == ()


def test_nothing_is_deleted_when_the_database_references_no_model_at_all():
    files = [info(f"1/2/{name(i)}") for i in range(5)]
    plan = plan_cleanup(files, set(), NOW, GRACE)
    assert plan.orphans == () and plan.refused and "no model files" in plan.refused


def test_with_no_references_leftover_temp_files_alone_may_still_be_cleaned():
    tmp = info(f"1/2/{name(1, 'json.tmp')}")
    plan = plan_cleanup([tmp], set(), NOW, GRACE)
    assert plan.refused is None and plan.orphans == (tmp,)
    assert plan_cleanup([], set(), NOW, GRACE).refused is None


def test_the_per_run_cap_deletes_the_oldest_first_and_reports_the_rest():
    ref = info(f"a/{name(0)}")
    orphans = [info(f"a/{name(i)}", age_days=20 + i) for i in range(1, 61)]
    plan = plan_cleanup([ref, *orphans], {ref.relative}, NOW, GRACE)
    assert len(plan.orphans) == MAX_DELETIONS_PER_RUN == 50 and plan.orphans_total == 60
    assert plan.orphans[0].relative == f"a/{name(60)}"  # the oldest
    assert plan_cleanup([ref, *orphans], {ref.relative}, NOW, GRACE, max_delete=0).orphans == ()


def test_inputs_are_validated():
    with pytest.raises(ValueError, match="timezone-aware"):
        plan_cleanup([], set(), datetime(2026, 11, 7), GRACE)
    for bad in (0, 1, MIN_ORPHAN_DAYS - 1):
        with pytest.raises(ValueError, match="grace_days"):
            plan_cleanup([], set(), NOW, bad)
    assert plan_cleanup([], set(), NOW, MIN_ORPHAN_DAYS).refused is None


def test_the_name_pattern_matches_exactly_what_save_model_writes():
    src = (Path(__file__).resolve().parents[2] / "app/ml/artifacts.py").read_text()
    assert (
        "rel = f\"{relative_dir.strip('/')}/model_{uuid.uuid4().hex}.{ext}\"" in src
    )  # 32 lowercase hex
    assert 'ext = "joblib" if fmt == "joblib_sklearn" else "json"' in src
    assert 'final.with_suffix(final.suffix + ".tmp")' in src
    for ok in (name(1), name(1, "joblib"), name(1, "json.tmp"), name(1, "joblib.tmp")):
        assert ARTIFACT_NAME.match(ok), ok
    for bad in (
        "model_x.json",
        "model_" + HEX[:31] + ".json",
        name(1, "pkl"),
        name(1, "json.tmp.tmp"),
    ):
        assert not ARTIFACT_NAME.match(bad), bad


def test_the_two_floors_agree():
    assert MIN_ORPHAN_DAYS == MIN_ORPHAN_ARTIFACT_DAYS == 7


# ----------------------------------------------------------------------------------------- real files in a temp dir


def make(base: Path, rel: str, age_days: float = 30, data: bytes = b"x" * 10) -> Path:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    stamp = (NOW - timedelta(days=age_days)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_scan_lists_regular_files_with_posix_relative_paths(tmp_path):
    make(tmp_path, f"1/2/{name(1)}", data=b"abc")
    make(tmp_path, f"3/{name(2, 'joblib')}")
    found = {f.relative: f for f in scan_artifacts(tmp_path)}
    assert set(found) == {f"1/2/{name(1)}", f"3/{name(2, 'joblib')}"}
    assert (
        found[f"1/2/{name(1)}"].size == 3
        and found[f"3/{name(2, 'joblib')}"].modified_at.tzinfo is not None
    )


def test_scan_never_follows_or_lists_symlinks(tmp_path):
    outside = tmp_path / "outside"
    base = tmp_path / "artifacts"
    make(outside, name(9))
    make(base, f"1/{name(1)}")
    try:
        (base / "link_dir").symlink_to(outside, target_is_directory=True)
        (base / "1" / name(8)).symlink_to(outside / name(9))
    except OSError:
        pytest.skip("creating symlinks is not permitted in this environment")
    assert {f.relative for f in scan_artifacts(base)} == {f"1/{name(1)}"}


def test_delete_removes_only_planned_files_and_tidies_empty_directories_but_never_the_root(
    tmp_path,
):
    keep = make(tmp_path, f"1/2/{name(1)}")
    gone = make(tmp_path, f"1/3/{name(2)}", 30, b"y" * 7)
    other = make(tmp_path, "1/3/README.txt")
    solo = make(tmp_path, f"9/9/{name(3, 'joblib.tmp')}", 30, b"z" * 5)
    plan = plan_cleanup(scan_artifacts(tmp_path), {f"1/2/{name(1)}"}, NOW, GRACE)
    assert {o.relative for o in plan.orphans} == {f"1/3/{name(2)}", f"9/9/{name(3, 'joblib.tmp')}"}
    deleted, freed = delete_orphans(tmp_path, plan.orphans)
    assert (deleted, freed) == (2, 12)
    assert keep.exists() and other.exists() and not gone.exists() and not solo.exists()
    assert (tmp_path / "1/3").exists()  # still holds README.txt
    assert not (tmp_path / "9").exists()  # emptied directories are removed
    assert tmp_path.exists()


def test_deleting_the_last_file_never_removes_the_artifact_directory_itself(tmp_path):
    base = tmp_path / "artifacts"
    make(base, f"1/2/{name(1)}", 30)
    only = scan_artifacts(base)
    assert delete_orphans(base, only)[0] == 1
    assert (
        base.is_dir() and not (base / "1").exists()
    )  # the emptied sub-directories go, the root stays


def test_a_file_changed_after_planning_is_left_alone(tmp_path):
    path = make(tmp_path, f"1/{name(1)}", 30)
    ref = make(tmp_path, f"1/{name(2)}", 30)
    plan = plan_cleanup(scan_artifacts(tmp_path), {f"1/{name(2)}"}, NOW, GRACE)
    assert [o.relative for o in plan.orphans] == [f"1/{name(1)}"]
    os.utime(path, None)  # touched now
    assert delete_orphans(tmp_path, plan.orphans) == (0, 0) and path.exists() and ref.exists()


def test_a_planned_path_that_became_a_symlink_or_vanished_is_skipped(tmp_path):
    real = make(tmp_path / "elsewhere", name(5), 30)
    planned = FileInfo(f"1/{name(1)}", datetime.fromtimestamp(real.stat().st_mtime, UTC), 10)
    (tmp_path / "1").mkdir()
    assert delete_orphans(tmp_path, [planned]) == (0, 0)  # vanished
    try:
        (tmp_path / "1" / name(1)).symlink_to(real)
    except OSError:
        pytest.skip("creating symlinks is not permitted in this environment")
    assert delete_orphans(tmp_path, [planned]) == (0, 0) and real.exists()


def test_delete_refuses_paths_that_leave_the_directory_or_have_unexpected_names(tmp_path):
    victim = make(tmp_path / "sibling", name(7), 30)
    base = tmp_path / "artifacts"
    base.mkdir()
    stamp = datetime.fromtimestamp(victim.stat().st_mtime, UTC)
    with pytest.raises(ArtifactIntegrityError):
        delete_orphans(base, [FileInfo(f"../sibling/{name(7)}", stamp, 10)])
    assert victim.exists()
    stranger = make(
        base, "1/important.db", 30
    )  # a REAL file with a name this system never generates
    planned = FileInfo("1/important.db", datetime.fromtimestamp(stranger.stat().st_mtime, UTC), 10)
    assert delete_orphans(base, [planned]) == (0, 0) and stranger.exists()


def test_the_maintenance_job_deletes_only_after_a_clean_plan_and_only_when_enabled():
    src = (Path(__file__).resolve().parents[2] / "app/features/maintenance/purge.py").read_text()
    body = src[src.index("def cleanup_artifacts") : src.index("def run_maintenance_job")]
    assert (
        'SELECT artifact_path FROM ml_model_versions"' in body
        and "WHERE" not in body.split("SELECT artifact_path")[1].split(")")[0]
    )
    assert (
        "if grace_days and plan.refused is None:" in body
    )  # report-only unless enabled, never when refused
    assert body.index("plan_cleanup(") < body.index("delete_orphans(")
    assert (
        "plan_cleanup(scan_artifacts(base), referenced, now, grace_days or MIN_ORPHAN_DAYS)" in body
    )  # the REAL referenced set
    assert re.search(r"settings\.orphan_artifact_days", src)
