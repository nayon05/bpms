"""Model artifact storage (filesystem + joblib/XGBoost). No FastAPI, no DB.

Security rules: artifacts live under the configured directory only (never a web root); stored paths are relative and
re-validated on every access; the SHA-256 recorded at registration is verified BEFORE loading (joblib is pickle-based,
so a file that was not written by this system and registered with a matching checksum is never loaded).
"""

import hashlib
import hmac
import os
import uuid
from pathlib import Path
from typing import Any

from app.jobs.states import ArtifactIntegrityError
from app.ml.errors import ModelUnavailable
from app.ml.registry_states import ARTIFACT_FORMATS


def permissions_warning(platform: str, artifact_dir: str) -> str | None:
    """A startup notice when owner-only permissions cannot be enforced (PURE).

    save_model asks for 0600/0700, which only POSIX honours. On Windows os.chmod merely toggles the read-only flag,
    so confidentiality of model files depends on the folder's ACL. Integrity is unaffected (SHA-256 is verified
    before any load).
    """
    if platform != "win32":
        return None
    return (
        f"Model files in {artifact_dir} are not owner-only on Windows (chmod has no effect there). Restrict "
        'ARTIFACT_DIR with an ACL, for example: icacls <ARTIFACT_DIR> /inheritance:r /grant:r "<service account>:(OI)(CI)F" '
        "(see docs/security.md)."
    )


def safe_artifact_path(base: Path, relative: str) -> Path:
    if not relative or relative.startswith(("/", "\\")) or ":" in relative or "\x00" in relative:
        raise ArtifactIntegrityError("artifact path must be a plain relative path")
    if ".." in Path(relative.replace("\\", "/")).parts:
        raise ArtifactIntegrityError("artifact path must not contain '..'")
    resolved, root = (base / relative).resolve(), base.resolve()
    if not resolved.is_relative_to(root):
        raise ArtifactIntegrityError("artifact path escapes the artifact directory")
    return resolved


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


DIR_MODE, FILE_MODE = 0o700, 0o600  # owner only (default)
GROUP_DIR_MODE, GROUP_FILE_MODE = (
    0o750,
    0o640,
)  # D-09: the group may read (the API hashes before promotion), never write


def save_model(
    base: Path, relative_dir: str, algorithm: str, model: Any, group_readable: bool = False
) -> tuple[str, str, str]:
    """Write atomically with restrictive permissions. Returns (relative_path, sha256, format).
    `group_readable` (setting ARTIFACT_GROUP_READABLE) adds group READ only; nobody but the owner can ever write."""
    fmt = ARTIFACT_FORMATS[algorithm]
    ext = "joblib" if fmt == "joblib_sklearn" else "json"
    rel = f"{relative_dir.strip('/')}/model_{uuid.uuid4().hex}.{ext}"
    final = safe_artifact_path(base, rel)
    dir_mode, file_mode = (
        (GROUP_DIR_MODE, GROUP_FILE_MODE) if group_readable else (DIR_MODE, FILE_MODE)
    )
    final.parent.mkdir(parents=True, exist_ok=True, mode=dir_mode)
    tmp = final.with_suffix(final.suffix + ".tmp")
    if fmt == "joblib_sklearn":
        import joblib

        joblib.dump(model, tmp)
    else:  # XGBoost native JSON: no pickle involved
        model.save_model(str(tmp))
    os.chmod(tmp, file_mode)
    os.replace(tmp, final)
    return rel, sha256_file(final), fmt


def verify_artifact(base: Path, relative: str, expected_sha256: str) -> Path:
    path = safe_artifact_path(base, relative)
    if not path.is_file():
        raise ArtifactIntegrityError("artifact file is missing")
    if not hmac.compare_digest(sha256_file(path), expected_sha256):
        raise ArtifactIntegrityError(
            "artifact checksum mismatch: the file was modified or corrupted"
        )
    return path


def load_model(base: Path, relative: str, expected_sha256: str, algorithm: str, fmt: str) -> Any:
    if ARTIFACT_FORMATS.get(algorithm) != fmt:
        raise ArtifactIntegrityError("artifact format does not match the registered algorithm")
    path = verify_artifact(base, relative, expected_sha256)  # checksum BEFORE any deserialization
    if fmt == "joblib_sklearn":
        import joblib

        return joblib.load(path)
    try:
        from xgboost import XGBRegressor
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ModelUnavailable("xgboost is not installed") from exc
    model = XGBRegressor()
    model.load_model(str(path))
    return model
