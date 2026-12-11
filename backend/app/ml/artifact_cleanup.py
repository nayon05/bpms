"""Orphaned model-file cleanup (backlog F7). No FastAPI, no database: the caller supplies the referenced paths.

An orphan is a file the worker wrote into ARTIFACT_DIR that no ml_model_versions row refers to. They are rare (the worker
removes its own file when registration fails) and appear only if a process dies between writing the file and committing the
row, or after a manual database restore. Deleting the wrong file destroys a model, so every rule below errs toward keeping:

* only names this system generates are ever considered: model_<32 hex>.joblib|json and their .tmp leftovers;
* a file referenced by ANY model version (candidate, active, archived, rejected: all keep their file) is kept;
* a file younger than the grace period (at least MIN_ORPHAN_DAYS) is kept, which also covers a job still registering it;
* if the database references NO model file at all while model files exist, nothing is deleted (a wrong or empty database,
  or files restored before the database, must never turn the whole directory into "orphans");
* symlinks are never followed or deleted; at most MAX_DELETIONS_PER_RUN files go per run; a file that changed after it was
  planned is left alone; every path is re-validated against the directory before it is touched.
"""

import os
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.ml.artifacts import safe_artifact_path

ARTIFACT_NAME = re.compile(r"^model_[0-9a-f]{32}\.(?:joblib|json)(?:\.tmp)?$")
MIN_ORPHAN_DAYS = 7
MAX_DELETIONS_PER_RUN = 50


@dataclass(frozen=True)
class FileInfo:
    relative: str  # POSIX-style path relative to the artifact directory
    modified_at: datetime  # timezone-aware
    size: int


@dataclass(frozen=True)
class CleanupPlan:
    orphans: tuple[
        FileInfo, ...
    ]  # safe to delete now: old enough, unreferenced, already capped, oldest first
    orphans_total: int  # old enough and unreferenced, before the per-run cap
    orphan_bytes: int
    protected_recent: int  # unreferenced but younger than the grace period
    refused: str | None  # why nothing may be deleted at all, if so


def _is_temp(relative: str) -> bool:
    return relative.endswith(".tmp")


def plan_cleanup(
    files: Sequence[FileInfo],
    referenced: Collection[str],
    now: datetime,
    grace_days: int,
    max_delete: int = MAX_DELETIONS_PER_RUN,
) -> CleanupPlan:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if grace_days < MIN_ORPHAN_DAYS:
        raise ValueError(f"grace_days must be at least {MIN_ORPHAN_DAYS}")
    refs = {r.replace("\\", "/") for r in referenced}
    ours = [f for f in files if ARTIFACT_NAME.match(f.relative.rsplit("/", 1)[-1])]
    models = [f for f in ours if not _is_temp(f.relative)]
    if models and not refs:
        return CleanupPlan(
            (),
            0,
            0,
            0,
            "the database references no model files; refusing to treat the directory as orphans",
        )
    unreferenced = [
        f for f in ours if f.relative not in refs
    ]  # a .tmp leftover is never in the referenced set
    cutoff = now - timedelta(days=grace_days)
    old = sorted(
        (f for f in unreferenced if f.modified_at <= cutoff),
        key=lambda f: (f.modified_at, f.relative),
    )
    return CleanupPlan(
        orphans=tuple(old[: max(0, max_delete)]),
        orphans_total=len(old),
        orphan_bytes=sum(f.size for f in old),
        protected_recent=len(unreferenced) - len(old),
        refused=None,
    )


# ------------------------------------------------------------------------------------ filesystem (thin, tested on tmp dirs)


def scan_artifacts(base: Path) -> list[FileInfo]:
    """Regular files under `base`. os.walk(followlinks=False) never descends into a symlinked directory and symlinked files
    are skipped below, so a link out of the directory is never listed (and so never deleted)."""
    found: list[FileInfo] = []
    for dirpath, _dirnames, filenames in os.walk(base, followlinks=False):
        here = Path(dirpath)
        for name in filenames:
            path = here / name
            if path.is_symlink() or not path.is_file():
                continue
            st = path.stat()
            found.append(
                FileInfo(
                    path.relative_to(base).as_posix(),
                    datetime.fromtimestamp(st.st_mtime, UTC),
                    st.st_size,
                )
            )
    return found


def delete_orphans(base: Path, orphans: Sequence[FileInfo]) -> tuple[int, int]:
    """Delete the planned files. Returns (files deleted, bytes). Anything that no longer matches the plan is skipped."""
    deleted = freed = 0
    root = base.resolve()
    for info in orphans:
        if not ARTIFACT_NAME.match(info.relative.rsplit("/", 1)[-1]):
            continue  # defence in depth: never an unexpected name
        path = safe_artifact_path(base, info.relative)  # raises if it would leave the directory
        raw = base / info.relative
        if raw.is_symlink() or not path.is_file():
            continue
        st = path.stat()
        if datetime.fromtimestamp(st.st_mtime, UTC) != info.modified_at:
            continue  # touched since it was planned: not ours to remove
        path.unlink()
        deleted, freed = deleted + 1, freed + st.st_size
        parent = path.parent
        while parent != root:  # tidy empty per-model directories, never the root
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    return deleted, freed
