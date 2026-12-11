"""Pure train / forecast pipeline on a series (no DB). DB orchestration lives in app/ml/tasks.py."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.ml.errors import InsufficientHistoryError
from app.ml.evaluation import EvalConfig, evaluate_series
from app.ml.features import HOUR, build_features, feature_columns_for, forecast_origin
from app.ml.holidays import HolidayContext, require_covered
from app.ml.models import fit_final_model, predict_with

OK, DEGRADED, STALE, INSUFFICIENT = (
    "OK",
    "DEGRADED_COMPLETENESS",
    "STALE_INPUT",
    "INSUFFICIENT_HISTORY",
)
MIN_USABLE_LAST_168 = 84


@dataclass
class TrainOutput:
    model: Any
    evaluation: dict[str, Any]
    hyperparameters: dict[str, Any]
    feature_columns: list[str]
    horizons: list[int]
    n_train_rows: int
    last_target_ts: str
    data_latency_hours: int = 0


@dataclass
class ForecastOutput:
    origin_ts: pd.Timestamp
    quality_status: str
    rows: list[tuple[int, pd.Timestamp, float]]  # (horizon, target_ts, predicted_mw)
    clipped_at_zero: int


def _jsonable(params: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(json.dumps(params, default=str))
    return result


def train_candidate(
    series: pd.Series, cfg: EvalConfig, holidays: HolidayContext | None = None
) -> TrainOutput:
    """Rolling-origin evaluation FIRST (raises InsufficientHistoryError), then a final fit on all labelled rows.
    D-07: with `holidays` (the calendar pinned at extraction) the model gets `target_is_holiday`; an uncovered date refuses."""
    evaluation = evaluate_series(series, cfg, holidays)
    s = series.loc[series.first_valid_index() : series.last_valid_index()]
    feats = build_features(s, cfg.horizons, cfg.data_latency_hours, holidays)
    labelled = feats[feats["y"].notna()]
    if len(labelled) < cfg.min_train_rows:
        raise InsufficientHistoryError(f"only {len(labelled)} labelled rows for the final fit")
    columns = feature_columns_for(holidays is not None)
    if holidays is not None:
        require_covered(labelled, holidays, "Training")
    model = fit_final_model(cfg.model_name, labelled, cfg.random_state, cfg.n_jobs, columns)
    return TrainOutput(
        model=model,
        evaluation=evaluation,
        hyperparameters=_jsonable(model.get_params()),
        feature_columns=columns,
        horizons=list(cfg.horizons),
        n_train_rows=int(len(labelled)),
        last_target_ts=str(labelled["target_ts"].max()),
        data_latency_hours=cfg.data_latency_hours,
    )


def assess_input_quality(
    series: pd.Series,
    origin: pd.Timestamp,
    now: pd.Timestamp,
    max_age_hours: float,
    completeness_threshold: float = 0.95,
    info_end: pd.Timestamp | None = None,
) -> str:
    """Priority: INSUFFICIENT_HISTORY > STALE_INPUT > DEGRADED_COMPLETENESS > OK.

    `origin` is the forecast moment (used for staleness); `info_end` is the newest interval that can actually be known (used for the
    history windows). They differ only when data-entry latency is configured: the hours between them are expected, not missing."""
    end = origin if info_end is None else info_end
    last168 = series.loc[end - 167 * HOUR : end]
    if int(last168.notna().sum()) < MIN_USABLE_LAST_168:
        return INSUFFICIENT
    age_hours = (
        now - (origin + HOUR)
    ).total_seconds() / 3600.0  # origin is an interval START; it ends at +1h
    if age_hours > max_age_hours:
        return STALE
    if float(series.loc[end - 23 * HOUR : end].notna().sum()) / 24.0 < completeness_threshold:
        return DEGRADED
    return OK


def forecast_from_series(
    model: Any,
    series: pd.Series,
    horizons: Iterable[int],
    now: pd.Timestamp,
    max_age_hours: float,
    n_jobs: int = 2,
    latency_hours: int = 0,
    holidays: HolidayContext | None = None,
) -> ForecastOutput:
    """Forecast from the last usable interval. Raises InsufficientHistoryError when recent data is too thin.

    `latency_hours` MUST be the value the model was trained with (it is stored in the model's feature_spec): the forecast moment is
    the newest entered interval plus that latency, and the features are computed as of the newest entered interval.
    D-07: `holidays` must be given exactly when the model was trained with the holiday feature (the calendar in force NOW);
    a target date outside the declared coverage refuses the forecast."""
    last = series.last_valid_index()
    if last is None:
        raise InsufficientHistoryError("series has no usable values")
    s = series.loc[:last]
    origin = forecast_origin(last, latency_hours)
    status = assess_input_quality(s, origin, now, max_age_hours, info_end=last)
    if status == INSUFFICIENT:
        raise InsufficientHistoryError(
            f"fewer than {MIN_USABLE_LAST_168} usable hours in the 168 hours before the origin"
        )
    extended = s.reindex(
        pd.date_range(s.index[0], origin, freq="h")
    )  # the not-yet-entered hours are NaN, never invented
    feats = build_features(extended, horizons, latency_hours, holidays)
    rows = feats[feats["origin_ts"] == origin].sort_values("horizon")
    if holidays is not None:
        require_covered(rows, holidays, "This forecast")
    pred, clipped = predict_with(model, rows, n_jobs, feature_columns_for(holidays is not None))
    out = [
        (int(h), t, float(p))
        for h, t, p in zip(rows["horizon"], rows["target_ts"], pred, strict=True)
    ]
    if not out or not np.isfinite([p for _, _, p in out]).all():
        raise ValueError("no valid forecast rows produced")
    return ForecastOutput(
        origin_ts=origin, quality_status=status, rows=out, clipped_at_zero=clipped
    )
