import tempfile
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.ml.artifacts import load_model, save_model
from app.ml.errors import InsufficientHistoryError
from app.ml.evaluation import EvalConfig
from app.ml.health import evaluate_health
from app.ml.pipeline import (
    DEGRADED,
    INSUFFICIENT,
    OK,
    STALE,
    assess_input_quality,
    forecast_from_series,
    train_candidate,
)
from tests.unit.synth import make_series

H = pd.Timedelta(hours=1)
CFG = EvalConfig(horizons=(1, 6, 24), max_folds=2, min_train_rows=200)


def _train(seed=21):  # type: ignore[no-untyped-def]
    s = make_series(days=60, seed=seed)
    return s, train_candidate(s, CFG)


def test_train_candidate_returns_evaluation_and_metadata() -> None:
    s, out = _train()
    assert out.evaluation["n_folds_used"] == 2
    iv = out.evaluation["intervals"]
    assert (
        out.evaluation["interval_coverage"] == iv["forward_evaluation"]["coverage"]
    )  # measured, not "not implemented"
    assert iv["publishable"] is False and any(
        "later fold" in r for r in iv["reasons"]
    )  # one test fold is not evidence
    assert (
        out.horizons == [1, 6, 24]
        and out.n_train_rows > 500
        and out.hyperparameters["max_iter"] == 200
    )
    assert out.feature_columns[0] == "lag_0"
    with pytest.raises(InsufficientHistoryError):
        train_candidate(make_series(days=20), CFG)


def test_forecast_rows_targets_bounds_and_determinism() -> None:
    s, out = _train()
    now = s.index[-1] + 2 * H
    a = forecast_from_series(out.model, s, out.horizons, now, max_age_hours=6)
    b = forecast_from_series(out.model, s, out.horizons, now, max_age_hours=6)
    assert a.origin_ts == s.index[-1] and a.quality_status == OK
    assert [h for h, _, _ in a.rows] == [1, 6, 24]
    assert all(t == a.origin_ts + h * H for h, t, _ in a.rows)  # target = origin + horizon
    assert all(np.isfinite(p) and p >= 0 for _, _, p in a.rows)
    assert [r[2] for r in a.rows] == [r[2] for r in b.rows]


def test_forecast_uses_only_data_up_to_the_origin() -> None:
    s, out = _train()
    base = forecast_from_series(out.model, s, out.horizons, s.index[-1] + 2 * H, 6)
    extended = pd.concat(
        [s, pd.Series([np.nan] * 5, index=pd.date_range(s.index[-1] + H, periods=5, freq="h"))]
    )
    same = forecast_from_series(
        out.model, extended, out.horizons, s.index[-1] + 2 * H, 6
    )  # trailing NaN ignored
    assert same.origin_ts == base.origin_ts and [r[2] for r in same.rows] == [
        r[2] for r in base.rows
    ]


def test_input_quality_statuses() -> None:
    s = make_series(days=30, seed=22)
    origin = s.index[-1]
    assert assess_input_quality(s, origin, origin + 2 * H, 6) == OK
    assert assess_input_quality(s, origin, origin + 30 * H, 6) == STALE
    gappy = s.copy()
    gappy.iloc[-16:-1] = np.nan  # 15 of the last 24 hours missing
    assert assess_input_quality(gappy, origin, origin + 2 * H, 6) == DEGRADED
    sparse = s.copy()
    sparse.iloc[-168:-1:2] = np.nan  # < 84 usable of the last 168
    sparse.iloc[-168:-1] = np.where(np.arange(167) % 3 == 0, sparse.iloc[-168:-1], np.nan)
    assert assess_input_quality(sparse, origin, origin + 2 * H, 6) == INSUFFICIENT
    assert assess_input_quality(s, origin, origin + 2 * H, 6, completeness_threshold=1.0) == OK


def test_insufficient_recent_data_produces_no_forecast() -> None:
    s, out = _train()
    thin = s.copy()
    thin.iloc[-168:-1] = np.where(np.arange(167) % 3 == 0, thin.iloc[-168:-1], np.nan)
    with pytest.raises(InsufficientHistoryError):
        forecast_from_series(out.model, thin, out.horizons, s.index[-1] + 2 * H, 6)
    empty = s.copy()
    empty[:] = np.nan
    with pytest.raises(InsufficientHistoryError):
        forecast_from_series(out.model, empty, out.horizons, s.index[-1] + 2 * H, 6)


def test_train_save_load_forecast_end_to_end() -> None:
    s, out = _train(seed=23)
    base = Path(tempfile.mkdtemp())
    rel, sha, fmt = save_model(base, "5/9", "hist_gbr", out.model)
    reloaded = load_model(base, rel, sha, "hist_gbr", fmt)
    now = s.index[-1] + 2 * H
    a = forecast_from_series(out.model, s, out.horizons, now, 6)
    b = forecast_from_series(reloaded, s, out.horizons, now, 6)
    assert [r[2] for r in a.rows] == [r[2] for r in b.rows]


def test_health_rules() -> None:
    from datetime import UTC, datetime

    now = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    kw = dict(
        now=now,
        active_models=2,
        last_forecast_success=now - timedelta(minutes=30),
        last_train_success=None,
        workers_last_seen=[now - timedelta(seconds=10)],
        queued_jobs=1,
        oldest_queued=now - timedelta(minutes=1),
        failed_last_24h=0,
        stale_after_minutes=180,
        worker_dead_after_seconds=60,
    )
    codes = lambda **o: {a["code"] for a in evaluate_health(**{**kw, **o})}  # noqa: E731
    assert codes() == set()
    assert codes(active_models=0) == {"NO_ACTIVE_MODEL"}
    assert "STALE_FORECASTS" in codes(last_forecast_success=now - timedelta(hours=5))
    assert "STALE_FORECASTS" in codes(last_forecast_success=None)
    assert "NO_WORKER_ALIVE" in codes(workers_last_seen=[now - timedelta(minutes=10)])
    assert "NO_WORKER_ALIVE" in codes(workers_last_seen=[])
    assert codes(active_models=0, queued_jobs=0, workers_last_seen=[]) == {
        "NO_ACTIVE_MODEL"
    }  # idle system is not an alarm
    assert "QUEUE_BACKLOG" in codes(oldest_queued=now - timedelta(minutes=20))
    assert "FAILED_JOBS" in codes(failed_last_24h=2)
