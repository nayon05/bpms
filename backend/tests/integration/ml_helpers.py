"""Shared builders for ML/registry integration tests (real PostgreSQL)."""

import json
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from app.config import Settings, get_settings
from app.ml.artifacts import save_model
from app.ml.evaluation import EvalConfig, evaluate_series
from app.ml.features import build_features
from app.ml.models import fit_final_model
from tests.integration.conftest import Seed
from tests.unit.synth import make_series

_CACHE: dict[str, Any] = {}


def settings_with_tmp_artifacts() -> Settings:
    return get_settings().model_copy(update={"artifact_dir": tempfile.mkdtemp()})


def sample_report() -> dict[str, Any]:
    """A REAL evaluation report produced from a synthetic series (pipeline test data only)."""
    if "report" not in _CACHE:
        rep = evaluate_series(
            make_series(days=70, seed=11),
            EvalConfig(horizons=(1, 24), max_folds=3, min_train_rows=200),
        )
        _CACHE["report"] = json.loads(json.dumps(rep, default=str))
    return _CACHE["report"]


def tiny_model() -> Any:
    if "model" not in _CACHE:
        f = build_features(make_series(days=30, seed=5), horizons=(1,)).dropna(subset=["y"])
        _CACHE["model"] = fit_final_model("hist_gbr", f)
    return _CACHE["model"]


def approved_target(seed: Seed, user_id: int, name: str = "t") -> int:
    tid = seed.one(
        "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, feeder_aggregation, "
        "eligible_statuses, created_by) VALUES (:n, 1, 'a long enough description', 'OPERATOR_ENTERED', "
        "CAST(:s AS jsonb), 'SUM', CAST(:e AS text[]), :u) RETURNING id",
        n=name,
        s=json.dumps({"type": "COLUMN", "column": "received_from_grid_mw"}),
        e=["APPROVED"],
        u=user_id,
    )
    seed.c.execute(
        text(
            "UPDATE ml_target_definitions SET status='APPROVED', hour_convention='HOUR_BEGINNING', "
            "approved_by=:u, approved_at=now(), approval_note='Signed by planning dept' WHERE id=:t"
        ),
        {"u": user_id, "t": tid},
    )
    return tid


def training_run(
    seed: Seed,
    target_id: int,
    pbs_id: int | None,
    user_id: int,
    status: str = "SUCCEEDED",
    *,
    feeder_id: int | None = None,
) -> int:
    """One subject (0040): pass pbs_id (retired PBS-level history, GF-11) or pbs_id=None with feeder_id."""
    return seed.one(
        "INSERT INTO ml_training_runs (target_definition_id, pbs_id, feeder_id, status, requested_by, date_from, date_to, "
        "model_name) VALUES (:t, :p, :f, :s, :u, '2026-01-01', '2026-02-01', 'hist_gbr') RETURNING id",
        t=target_id,
        p=pbs_id,
        f=feeder_id,
        s=status,
        u=user_id,
    )


def model_version(
    seed: Seed,
    settings: Settings,
    target_id: int,
    pbs_id: int | None,
    user_id: int,
    *,
    feeder_id: int | None = None,
    status: str = "CANDIDATE",
    real_artifact: bool = True,
    evaluation: dict[str, Any] | None = None,
    supersedes: int | None = None,
    model: Any = None,
    feature_spec: dict[str, Any] | None = None,
) -> int:
    run = training_run(seed, target_id, pbs_id, user_id, feeder_id=feeder_id)
    sub = f"feeder-{feeder_id}" if feeder_id is not None else str(pbs_id)
    if real_artifact:
        rel, sha, fmt = save_model(
            Path(settings.artifact_dir), f"{target_id}/{sub}", "hist_gbr", model or tiny_model()
        )
    else:
        rel, sha, fmt = f"{target_id}/{sub}/fake.joblib", "a" * 64, "joblib_sklearn"
    active = status == "ACTIVE"
    return seed.one(
        "INSERT INTO ml_model_versions (target_definition_id, pbs_id, feeder_id, training_run_id, algorithm, artifact_path, "
        "artifact_sha256, artifact_format, feature_spec, hyperparameters, dataset_hash, data_cutoff, evaluation, status, "
        "supersedes_id, promoted_by, promoted_at, acceptance) VALUES (:t, :p, :f, :r, 'hist_gbr', :rel, :sha, :fmt, "
        "CAST(:fs AS jsonb), CAST('{}' AS jsonb), :dh, now(), CAST(:ev AS jsonb), :st, :sup, :pb, :pa, CAST(:acc AS jsonb)) "
        "RETURNING id",
        t=target_id,
        p=pbs_id,
        f=feeder_id,
        r=run,
        rel=rel,
        sha=sha,
        fmt=fmt,
        fs=json.dumps(feature_spec or {"horizons": [1, 24]}),
        dh="b" * 64,
        ev=json.dumps(sample_report() if evaluation is None else evaluation),
        st=status,
        sup=supersedes,
        pb=user_id if active else None,
        pa="2026-01-01T00:00:00+00" if active else None,
        acc=json.dumps({"passed": True}) if active else None,
    )


def declare_holiday_coverage(
    conn: Connection, covered_from: str = "2000-01-01", covered_to: str = "2100-12-31"
) -> int:
    """D-07: new training needs a declared holiday-calendar coverage; tests that train declare one (an empty calendar inside it
    means 'no holidays', which is what these tests intend). Returns the version number."""
    n = conn.execute(
        text("SELECT coalesce(max(version_no), 0) + 1 FROM holiday_coverage_versions")
    ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO holiday_coverage_versions (version_no, covered_from, covered_to, reason) "
            "VALUES (:n, :f, :t, 'test coverage')"
        ),
        {"n": n, "f": covered_from, "t": covered_to},
    )
    return int(n)
