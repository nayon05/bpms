import os
import pickle
import stat
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

from app.jobs.states import ArtifactIntegrityError
from app.ml.artifacts import (
    load_model,
    safe_artifact_path,
    save_model,
    sha256_file,
    verify_artifact,
)
from app.ml.features import FEATURE_COLUMNS, build_features
from app.ml.models import fit_final_model, predict_with
from tests.unit.synth import make_series

FLAG = {"executed": False}


class Evil:
    def __reduce__(self):  # runs on unpickle: proves whether anything was deserialized
        return (FLAG.__setitem__, ("executed", True))


def trained():  # type: ignore[no-untyped-def]
    f = build_features(make_series(days=40, seed=3), horizons=(1,)).dropna(subset=["y"])
    return fit_final_model("hist_gbr", f), f


def test_path_safety() -> None:
    base = Path(tempfile.mkdtemp())
    assert safe_artifact_path(base, "a/b/model.joblib") == (base / "a/b/model.joblib").resolve()
    for bad in (
        "",
        "/etc/passwd",
        "../x",
        "a/../../x",
        "a/../b/../../x",
        "C:\\x",
        "\\\\server\\share",
        "a\x00b",
        "a:b",
    ):
        with pytest.raises(ArtifactIntegrityError):
            safe_artifact_path(base, bad)


def test_symlink_escape_is_rejected() -> None:
    base = Path(tempfile.mkdtemp())
    outside = Path(tempfile.mkdtemp())
    try:
        (base / "link").symlink_to(outside, target_is_directory=True)
    except (
        OSError
    ):  # Windows without the symlink privilege (or Developer Mode): cannot be exercised here
        pytest.skip("creating symlinks is not permitted in this environment")
    with pytest.raises(ArtifactIntegrityError):
        safe_artifact_path(base, "link/model.joblib")  # symlink escape


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX modes: chmod cannot restrict files on Windows (use ACLs)"
)
def test_artifact_files_and_directories_are_owner_only() -> None:
    base = Path(tempfile.mkdtemp())
    model, _ = trained()
    rel, _, _ = save_model(base, "1/2", "hist_gbr", model)
    path = safe_artifact_path(base, rel)
    assert (
        stat.S_IMODE(os.stat(path).st_mode) == 0o600
        and stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    )


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX modes: chmod cannot restrict files on Windows (use ACLs)"
)
def test_group_readable_artifacts_give_the_group_read_but_never_write() -> None:
    # D-09: the API account (group bpms-artifacts) must hash a model before promotion; it must never be able to change one.
    base = Path(tempfile.mkdtemp())
    model, _ = trained()
    old = os.umask(0o027)  # the systemd worker unit's UMask
    try:
        rel, sha, _ = save_model(base, "3/4", "hist_gbr", model, group_readable=True)
    finally:
        os.umask(old)
    path = safe_artifact_path(base, rel)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o640
    assert (
        stat.S_IMODE(os.stat(path.parent).st_mode) == 0o750
        and stat.S_IMODE(os.stat(path.parent.parent).st_mode) == 0o750
    )
    assert verify_artifact(base, rel, sha) == path


def test_roundtrip_predictions_identical() -> None:
    base = Path(tempfile.mkdtemp())
    model, f = trained()
    rel, sha, fmt = save_model(base, "1/2", "hist_gbr", model)
    assert (
        fmt == "joblib_sklearn"
        and len(sha) == 64
        and rel.startswith("1/2/model_")
        and rel.endswith(".joblib")
    )
    path = safe_artifact_path(base, rel)
    assert not list(path.parent.glob("*.tmp"))  # atomic write left no temp file
    loaded = load_model(base, rel, sha, "hist_gbr", fmt)
    rows = f.head(50)
    assert np.array_equal(predict_with(model, rows)[0], predict_with(loaded, rows)[0])
    assert sha == sha256_file(path) and verify_artifact(base, rel, sha) == path


def test_tampered_artifact_is_rejected_before_deserialization() -> None:
    base = Path(tempfile.mkdtemp())
    model, _ = trained()
    rel, sha, fmt = save_model(base, "1/2", "hist_gbr", model)
    path = safe_artifact_path(base, rel)
    path.write_bytes(pickle.dumps(Evil()))  # attacker swaps in a malicious pickle
    FLAG["executed"] = False
    with pytest.raises(ArtifactIntegrityError):
        load_model(base, rel, sha, "hist_gbr", fmt)
    assert FLAG["executed"] is False  # nothing was unpickled
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(ArtifactIntegrityError):
        verify_artifact(base, rel, sha)


def test_missing_file_and_format_mismatch_rejected() -> None:
    base = Path(tempfile.mkdtemp())
    model, _ = trained()
    rel, sha, fmt = save_model(base, "1/2", "hist_gbr", model)
    with pytest.raises(ArtifactIntegrityError):
        load_model(base, "1/2/nope.joblib", sha, "hist_gbr", fmt)
    with pytest.raises(ArtifactIntegrityError):
        load_model(base, rel, sha, "xgboost", fmt)  # algorithm/format disagree
    with pytest.raises(ArtifactIntegrityError):
        load_model(base, rel, sha, "hist_gbr", "xgboost_json")


def test_a_windows_worker_is_told_that_model_files_are_not_owner_only() -> None:
    from app.ml.artifacts import permissions_warning

    note = permissions_warning("win32", "D:\\bpms\\artifacts")
    assert note and "D:\\bpms\\artifacts" in note and "icacls" in note and "security.md" in note
    assert (
        "integrity" not in note.lower()
    )  # confidentiality only: checksums still protect against tampering
    for platform in ("linux", "darwin"):
        assert permissions_warning(platform, "/var/lib/bpms") is None


def test_the_worker_calls_the_notice_with_the_real_platform_and_folder() -> None:
    src = (Path(__file__).resolve().parents[2] / "workers/main.py").read_text()
    assert (
        "permissions_warning(sys.platform, str(settings.artifact_dir))" in src
        and "import sys" in src
    )
