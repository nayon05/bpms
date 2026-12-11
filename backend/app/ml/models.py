"""Candidate model factory. CPU-only, single-server friendly (thread-capped).

hist_gbr  : scikit-learn HistGradientBoostingRegressor (verified in the authoring sandbox).
xgboost   : XGBRegressor, the mandated primary candidate. NOT installed in the authoring sandbox, so this code path
            is UNTESTED there; run the evaluation tests with xgboost installed before relying on it.
Serialization (XGBoost native JSON / checksummed joblib) belongs to the registry in Phase 9.
"""

from typing import Any

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from app.ml.errors import ModelUnavailable
from app.ml.features import FEATURE_COLUMNS

MODEL_NAMES = ("hist_gbr", "xgboost")


def make_model(name: str, random_state: int = 42, n_jobs: int = 2) -> Any:
    if name == "hist_gbr":
        from sklearn.ensemble import HistGradientBoostingRegressor

        return HistGradientBoostingRegressor(
            max_iter=200,
            learning_rate=0.05,
            max_depth=4,
            min_samples_leaf=40,
            l2_regularization=1.0,
            early_stopping=False,
            random_state=random_state,
        )
    if name == "xgboost":
        try:
            from xgboost import XGBRegressor
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise ModelUnavailable("xgboost is not installed") from exc
        return XGBRegressor(
            n_estimators=300,
            learning_rate=0.05,
            max_depth=4,
            subsample=0.8,
            colsample_bytree=0.8,
            min_child_weight=5,
            reg_lambda=1.0,
            tree_method="hist",
            n_jobs=n_jobs,
            random_state=random_state,
        )
    raise ValueError(f"unknown model {name!r}; choose from {MODEL_NAMES}")


def fit_final_model(
    name: str,
    train: pd.DataFrame,
    random_state: int = 42,
    n_jobs: int = 2,
    columns: list[str] | None = None,
) -> Any:
    """Fit on all labelled rows (used for the model that gets registered)."""
    model = make_model(name, random_state, n_jobs)
    with threadpool_limits(limits=n_jobs):
        model.fit(
            train[columns or list(FEATURE_COLUMNS)].to_numpy(dtype=float),
            train["y"].to_numpy(dtype=float),
        )
    return model


def predict_with(
    model: Any, rows: pd.DataFrame, n_jobs: int = 2, columns: list[str] | None = None
) -> tuple[np.ndarray, int]:
    """Validated, non-negative predictions and the number clipped at zero."""
    with threadpool_limits(limits=n_jobs):
        raw = np.asarray(
            model.predict(rows[columns or list(FEATURE_COLUMNS)].to_numpy(dtype=float)), dtype=float
        )
    if not np.isfinite(raw).all():
        raise ValueError("model produced non-finite predictions")
    return np.clip(raw, 0.0, None), int((raw < 0).sum())


def fit_predict(
    name: str,
    train: pd.DataFrame,
    test: pd.DataFrame,
    random_state: int = 42,
    n_jobs: int = 2,
    columns: list[str] | None = None,
) -> tuple[np.ndarray, int]:
    """Fit on `train`, predict `test`. Returns (predictions, number clipped at zero).

    Predictions are validated finite and clipped to >= 0 (power is non-negative); the clip count is reported."""
    cols = columns or list(FEATURE_COLUMNS)
    model = make_model(name, random_state, n_jobs)
    with threadpool_limits(limits=n_jobs):
        model.fit(train[cols].to_numpy(dtype=float), train["y"].to_numpy(dtype=float))
        raw = np.asarray(model.predict(test[cols].to_numpy(dtype=float)), dtype=float)
    if not np.isfinite(raw).all():
        raise ValueError("model produced non-finite predictions")
    clipped = int((raw < 0).sum())
    return np.clip(raw, 0.0, None), clipped
