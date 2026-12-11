"""Rolling-origin (expanding-window) evaluation of the candidate model against seasonal baselines (PURE).

Chronology rules (enforced here, tested in tests/unit/test_ml_evaluation.py):
  * training rows: target_ts <= train_end            (nothing in a training label lies beyond the cutoff)
  * test rows:     origin_ts >= train_end and target_ts <= test_end   (forecasts are issued after the cutoff)
  * no shuffling; later folds only ADD data; models are refit per fold; no scalers/encoders are used.
Metrics: MAE, RMSE, WAPE (only where sum|y| > 0), bias, per horizon / fold / data-quality condition.
Prediction intervals (app.ml.intervals): split-conformal half-widths per horizon, coverage MEASURED forward in time;
`intervals.publishable` says whether the documented publication rule passed. `interval_coverage` is that measured coverage
(None when there was no later fold to test on). Forecast bounds stay NULL unless the rule passed AND intervals are enabled.
Nothing here may be quoted as 'accuracy' unless it came from REAL, approved data.
"""

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.ml import baselines, intervals
from app.ml.errors import InsufficientHistoryError
from app.ml.features import (
    HOUR,
    MAX_HORIZON,
    MAX_LATENCY_HOURS,
    build_features,
    feature_columns_for,
    series_from_dataset,
    validate_series,
)
from app.ml.holidays import HOLIDAY_COLUMN, HolidayContext, holiday_days_in, require_covered
from app.ml.models import fit_predict

DAY = pd.Timedelta(days=1)


@dataclass(frozen=True)
class EvalConfig:
    # Engineering defaults for conservative evaluation on short history; NOT business acceptance thresholds.
    horizons: tuple[int, ...] = tuple(range(1, MAX_HORIZON + 1))
    min_train_days: int = 28
    test_days: int = 7
    step_days: int = 7
    max_folds: int = 8
    min_train_rows: int = 500
    min_usable_fraction: float = 0.5
    low_completeness_threshold: float = 0.95
    model_name: str = "hist_gbr"
    random_state: int = 42
    n_jobs: int = 2
    data_latency_hours: int = (
        0  # how late entries arrive (a configured business fact; see app.ml.features)
    )


@dataclass(frozen=True)
class Fold:
    index: int
    train_end: pd.Timestamp
    test_end: pd.Timestamp


def plan_folds(first_ts: pd.Timestamp, last_ts: pd.Timestamp, cfg: EvalConfig) -> list[Fold]:
    folds: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    train_end = first_ts + cfg.min_train_days * DAY
    while train_end + cfg.test_days * DAY <= last_ts:
        folds.append((train_end, train_end + cfg.test_days * DAY))
        train_end += cfg.step_days * DAY
    folds = folds[-cfg.max_folds :]  # most recent windows
    if not folds:
        span = (last_ts - first_ts) / DAY
        raise InsufficientHistoryError(
            f"{span:.1f} days of history; need at least {cfg.min_train_days + cfg.test_days} "
            f"(min_train_days={cfg.min_train_days} + test_days={cfg.test_days}) for one rolling-origin fold"
        )
    return [Fold(i, a, b) for i, (a, b) in enumerate(folds)]


def _f(x: Any) -> float | None:
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else float(x)


def metrics(y: np.ndarray, p: np.ndarray) -> dict[str, Any]:
    y, p = np.asarray(y, dtype=float), np.asarray(p, dtype=float)
    n = int(len(y))
    if n == 0:
        return {"n": 0, "mae": None, "rmse": None, "wape": None, "bias": None, "bias_pct": None}
    err = p - y
    denom = float(np.abs(y).sum())
    mean_y = float(y.mean())
    return {
        "n": n,
        "mae": _f(np.abs(err).mean()),
        "rmse": _f(np.sqrt((err**2).mean())),
        "wape": _f(np.abs(err).sum() / denom)
        if denom > 0
        else None,  # undefined when all actuals are 0
        "bias": _f(err.mean()),  # >0: over-forecast
        "bias_pct": _f(err.mean() / mean_y * 100.0) if mean_y > 0 else None,
    }


def _improvement(wape_base: float | None, wape_cand: float | None) -> float | None:
    if wape_base is None or wape_cand is None or wape_base <= 0:
        return None
    return _f((wape_base - wape_cand) / wape_base * 100.0)


def _vs_baseline(df: pd.DataFrame, name: str) -> dict[str, Any]:
    sub = df[df[f"pred_{name}"].notna()]
    c, b = metrics(sub["y"], sub["pred_candidate"]), metrics(sub["y"], sub[f"pred_{name}"])
    return {
        "rows": int(len(sub)),
        "candidate": c,
        "baseline": b,
        "relative_improvement_pct": _improvement(b["wape"], c["wape"]),
    }


def evaluate_series(
    series: pd.Series, cfg: EvalConfig = EvalConfig(), holidays: HolidayContext | None = None
) -> dict[str, Any]:
    validate_series(series)
    if series.notna().sum() == 0:
        raise InsufficientHistoryError("series has no usable values")
    # Judge missingness only INSIDE the observed history. Hours before the first (or after the last) usable
    # value are "no history", not "missing data": the requested window (default 365 days) is usually longer
    # than the history that exists, and counting that would reject a PBS with 70 perfect days.
    first, last = series.first_valid_index(), series.last_valid_index()
    series = series.loc[first:last]
    usable_fraction = float(series.notna().mean())
    if usable_fraction < cfg.min_usable_fraction:
        raise InsufficientHistoryError(
            f"only {usable_fraction:.0%} of the hours between the first and last observed hour are usable "
            f"(< {cfg.min_usable_fraction:.0%})"
        )
    if not 0 <= cfg.data_latency_hours <= MAX_LATENCY_HOURS:
        raise ValueError(f"data_latency_hours must be within 0..{MAX_LATENCY_HOURS}")
    feats = build_features(series, cfg.horizons, cfg.data_latency_hours, holidays)
    columns = feature_columns_for(holidays is not None)
    coverage_checked = holidays is None
    folds = plan_folds(series.index[0], series.index[-1], cfg)

    parts: list[pd.DataFrame] = []
    fold_info: list[dict[str, Any]] = []
    clipped_total = 0
    for fold in folds:
        labelled = feats[feats["y"].notna()]
        # Latency: at the first forecast moment of the fold (train_end) the newest L hours have not been entered yet, so labels for
        # targets inside that window were not available to a model trained "as of" the fold origin. Purge them.
        train = labelled[labelled["target_ts"] <= fold.train_end - cfg.data_latency_hours * HOUR]
        test = labelled[
            (labelled["origin_ts"] >= fold.train_end) & (labelled["target_ts"] <= fold.test_end)
        ]
        info = {
            "fold": fold.index,
            "train_end": fold.train_end.isoformat(),
            "test_end": fold.test_end.isoformat(),
            "n_train": int(len(train)),
            "n_test": int(len(test)),
            "skipped": None,
        }
        if len(train) < cfg.min_train_rows or test.empty:
            info["skipped"] = f"insufficient rows (train={len(train)}, test={len(test)})"
            fold_info.append(info)
            continue
        if (
            holidays is not None and not coverage_checked
        ):  # D-07: an uncovered date is unknown, never 'no holiday'. Checked only once a fold can be fitted,
            require_covered(
                labelled, holidays, "Training"
            )  # so "too little history" (which coverage cannot fix) wins
            coverage_checked = True
        pred, clipped = fit_predict(
            cfg.model_name, train, test, cfg.random_state, cfg.n_jobs, columns
        )
        clipped_total += clipped
        t = test[["origin_ts", "target_ts", "horizon", "completeness_24", "y"]].copy()
        t["on_holiday"] = test[HOLIDAY_COLUMN].to_numpy() if holidays is not None else 0.0
        t["fold"] = fold.index
        t["pred_candidate"] = pred
        for b in baselines.BASELINES:
            t[f"pred_{b}"] = baselines.predict_baseline(test, b).to_numpy()
        parts.append(t)
        fold_info.append(info)
    if not parts:
        raise InsufficientHistoryError("no fold had enough training rows; more history is required")
    allt = pd.concat(parts, ignore_index=True)

    comparison = {b: _vs_baseline(allt, b) for b in baselines.BASELINES}
    usable = {b: c for b, c in comparison.items() if c["relative_improvement_pct"] is not None}
    # Conservative: the strongest baseline is the one the candidate beats by the LEAST.
    best = min(usable, key=lambda b: usable[b]["relative_improvement_pct"]) if usable else None

    by_horizon = []
    for h in cfg.horizons:
        sub = allt[allt["horizon"] == h]
        if sub.empty:
            continue
        by_horizon.append(
            {
                "horizon": h,
                "n": int(len(sub)),
                "candidate": metrics(sub["y"], sub["pred_candidate"]),
                "baselines": {b: _vs_baseline(sub, b) for b in baselines.BASELINES},
            }
        )

    thr = cfg.low_completeness_threshold
    by_quality = {}
    for label, mask in (
        ("high_completeness", allt["completeness_24"] >= thr),
        ("degraded_completeness", allt["completeness_24"] < thr),
    ):
        sub = allt[mask]
        by_quality[label] = {
            "n": int(len(sub)),
            "candidate": metrics(sub["y"], sub["pred_candidate"]),
            "best_baseline": _vs_baseline(sub, best) if best and len(sub) else None,
        }

    per_fold = []
    for k, sub in allt.groupby("fold"):
        per_fold.append(
            {
                "fold": int(k),
                "candidate_wape": metrics(sub["y"], sub["pred_candidate"])["wape"],
                "best_baseline_wape": _vs_baseline(sub, best)["baseline"]["wape"] if best else None,
            }
        )

    lat = cfg.data_latency_hours
    if lat:
        latency_note = (
            f'Entries are assumed to arrive {lat} h late: features use data up to {lat} h before the forecast moment, the "same hour '
            f'yesterday" reference is unavailable for horizons above {max(0, 24 - lat)} h, and the effective lead time is horizon + {lat} h. '
            "The delay is a configured assumption; verify it against real entry timestamps."
        )
    else:
        latency_note = "Origin-interval availability is assumed immediate (no data-entry latency); real latency would lengthen effective horizons."
    interval_info = intervals.interval_report(allt, tuple(cfg.horizons))
    forward = interval_info["forward_evaluation"]
    span_days = float((series.index[-1] - series.index[0]) / DAY) + 1 / 24
    if interval_info["publishable"]:
        ci = forward["coverage_ci95"]
        interval_note = (
            f"Prediction intervals ({interval_info['nominal']:.0%}, split-conformal) passed the publication rule: coverage measured "
            f"forward in time was {forward['coverage']:.1%} on {forward['n_test_points']} held-out points (95% CI {ci[0]:.1%} to "
            f"{ci[1]:.1%}). They are advisory: one width per horizon ignores hour-of-day effects and errors are autocorrelated."
        )
    else:
        interval_note = (
            "Prediction intervals are not published: " + "; ".join(interval_info["reasons"]) + "."
        )
    if holidays is None:
        holiday_info: dict[str, Any] = {"used": False}
        holiday_note = (
            "Holiday effects are not modelled (this model was trained without the holiday feature)."
        )
    else:
        n_days = holiday_days_in(feats[feats["y"].notna()], holidays)
        n_test = int((allt["on_holiday"] == 1.0).sum())
        holiday_info = {
            "used": True,
            **holidays.spec(),
            "holiday_days_in_history": n_days,
            "test_points_on_holidays": n_test,
        }
        holiday_note = (
            f"Holidays come from central calendar revision {holidays.calendar_revision} (coverage version "
            f"{holidays.coverage_version}). The history contains {n_days} holiday day(s) and the evaluation {n_test} "
            "holiday test point(s); with so few examples the holiday effect is estimated weakly and is not validated separately."
        )
    limitations = [
        interval_note,
        holiday_note,
        latency_note,
        "The strongest baseline is chosen on the test windows themselves, which is conservative against the candidate.",
    ]
    if span_days < 365:
        limitations.insert(
            0,
            f"Only {span_days:.0f} days of history: annual seasonality cannot be learned or validated.",
        )
    if len([f for f in fold_info if not f["skipped"]]) < 4:
        limitations.append(
            "Fewer than 4 evaluation folds: results are unstable and should not be over-interpreted."
        )

    return {
        "config": asdict(cfg),
        "model": cfg.model_name,
        "data": {
            "first_ts": series.index[0].isoformat(),
            "last_ts": series.index[-1].isoformat(),
            "span_days": round(span_days, 1),
            "usable_fraction": round(usable_fraction, 4),
        },
        "folds": fold_info,
        "n_folds_used": len(parts),
        "test_rows": int(len(allt)),
        "holidays": holiday_info,
        "candidate": metrics(allt["y"], allt["pred_candidate"]),
        "comparison": comparison,
        "best_baseline": best,
        "by_horizon": by_horizon,
        "by_data_quality": by_quality,
        "per_fold": per_fold,
        "prediction_coverage": 1.0,
        "interval_coverage": forward["coverage"],
        "intervals": interval_info,
        "data_latency_hours": lat,
        "predictions_clipped_at_zero": clipped_total,
        "limitations": limitations,
    }


def evaluate_dataset(
    frame: pd.DataFrame, cfg: EvalConfig = EvalConfig(), dataset_hash: str | None = None
) -> dict[str, Any]:
    """Evaluate every PBS series of a dataset frame separately (per-PBS models; a global model is a later option)."""
    out: dict[str, Any] = {"dataset_hash": dataset_hash, "pbs": {}}
    for pbs_id in sorted(frame["pbs_id"].unique()):
        try:
            out["pbs"][int(pbs_id)] = evaluate_series(series_from_dataset(frame, int(pbs_id)), cfg)
        except InsufficientHistoryError as exc:
            out["pbs"][int(pbs_id)] = {"skipped": str(exc)}
    return out
