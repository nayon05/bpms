"""Actual-versus-forecast scoring (PURE pandas). Uses the same metric definitions as the offline evaluation.

Rules: only forecasts whose target interval has COMPLETED (target_ts + 1h <= now) are scored; a forecast with no usable
actual is counted (matched_pct shows it) but excluded from the error metrics; actuals are 'as known now'.
Small samples are flagged. Nothing here asserts that a model is accurate.

Interval coverage: of the matched forecasts that CARRIED bounds, the share whose actual fell inside [lower, upper]. It is measured on live
forecasts, so it can disagree with the coverage measured at training time; both are shown, neither is hidden. None when no scored forecast
had bounds."""

from typing import Any

import numpy as np
import pandas as pd

from app.ml.evaluation import metrics

HOUR = pd.Timedelta(hours=1)
SMALL_SAMPLE = (
    30  # presentation heuristic only: below this many matched forecasts, treat results as anecdotal
)


def _row(keys: dict[str, Any], f: pd.DataFrame) -> dict[str, Any]:
    matched = f[f["actual"].notna()]
    m = metrics(matched["actual"].to_numpy(float), matched["predicted_mw"].to_numpy(float))
    n, k = int(len(f)), int(len(matched))
    bounded = matched[matched["lower_mw"].notna() & matched["upper_mw"].notna()]
    n_iv = int(len(bounded))
    covered = (
        int(
            (
                (bounded["actual"] >= bounded["lower_mw"])
                & (bounded["actual"] <= bounded["upper_mw"])
            ).sum()
        )
        if n_iv
        else 0
    )
    return {
        **keys,
        "n_forecasts": n,
        "n_matched": k,
        "matched_pct": round(k * 100.0 / n, 2) if n else None,
        "mae": m["mae"],
        "rmse": m["rmse"],
        "wape": m["wape"],
        "bias": m["bias"],
        "bias_pct": m["bias_pct"],
        "small_sample": k < SMALL_SAMPLE,
        "n_interval": n_iv,
        "interval_coverage": round(covered / n_iv, 4) if n_iv else None,
        "interval_small_sample": n_iv < SMALL_SAMPLE,
    }


def score_forecasts(
    forecasts: pd.DataFrame, actuals: pd.Series, now: pd.Timestamp
) -> tuple[list[dict[str, Any]], int]:
    """Returns (groups, pending). Groups: one per (model, horizon) plus one per model with horizon_hours=None.
    `pending` = forecasts whose target interval has not finished yet."""
    if forecasts.empty:
        return [], 0
    f = forecasts.copy()
    f["target_ts"] = pd.to_datetime(f["target_ts"])
    complete = (f["target_ts"] + HOUR) <= now
    pending = int((~complete).sum())
    f = f[complete].copy()
    if f.empty:
        return [], pending
    if actuals.index.has_duplicates:
        raise ValueError("actuals must have a unique timestamp index")
    f["actual"] = actuals.astype(float).reindex(pd.DatetimeIndex(f["target_ts"])).to_numpy()
    f["predicted_mw"] = f["predicted_mw"].astype(float)
    for bound in (
        "lower_mw",
        "upper_mw",
    ):  # callers that have no bounds (older code, tests) simply have none
        f[bound] = f[bound].astype(float) if bound in f.columns else np.nan
    out: list[dict[str, Any]] = []
    for (mv, algo, tgt), g in f.groupby(
        ["model_version_id", "algorithm", "target_definition_id"], sort=True
    ):
        base = {
            "model_version_id": int(mv),
            "algorithm": str(algo),
            "target_definition_id": int(tgt),
        }
        out.append(_row({**base, "horizon_hours": None}, g))
        for h, gh in g.groupby("horizon_hours", sort=True):
            out.append(_row({**base, "horizon_hours": int(h)}, gh))
    return out, pending
