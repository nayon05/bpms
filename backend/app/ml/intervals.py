"""Prediction intervals (PURE: numpy/pandas only; no database, no settings, no clock).

METHOD  split-conformal, absolute residuals, one half-width per forecast horizon.
        For a horizon h, take the out-of-fold errors |y - prediction| from the rolling-origin evaluation (every one of
        them is a genuine out-of-sample forecast), and use the ceil((n+1)(1-alpha))-th smallest as the half-width q_h.
        interval = [max(0, prediction - q_h), prediction + q_h]  (power cannot be negative; clipping at 0 cannot
        reduce coverage because the actual is >= 0).

EVIDENCE The coverage that matters is NOT the theoretical guarantee (time-series errors are autocorrelated and their size
        depends on the hour of day, so exchangeability does not hold). It is MEASURED FORWARD IN TIME: every fold is
        scored with half-widths calibrated only on strictly EARLIER folds, exactly as production would use them.

GATE    Intervals are published only if all of these hold (constants below; deliberately conservative engineering rule,
        NOT a business acceptance threshold, and switched on separately by FORECAST_INTERVALS_ENABLED):
          * at least MIN_TEST_FOLDS later folds to test on (so at least MIN_TEST_FOLDS + 1 folds in all): coverage measured on
            one or two test weeks says almost nothing, because per-fold coverage swings widely (68% to 92% was observed);
          * at least MIN_TEST_POINTS_OVERALL held-out points overall, and MIN_TEST_POINTS_PER_REQUIRED_HORIZON for each
            product horizon (1 h and 24 h) that was evaluated;
          * measured coverage >= NOMINAL - TOLERANCE overall AND for each product horizon;
          * each product horizon has at least MIN_CALIBRATION_PER_HORIZON calibration errors for its final half-width.
        Over-coverage (intervals wider than necessary) is reported, never hidden, but does not block publication.

LIMITS  One constant width per horizon ignores that errors are larger at peak hours; coverage is right on average, not
        necessarily at every hour. A short history gives few folds and wide uncertainty about the coverage itself (a Wilson
        95% interval is reported next to every coverage). The numbers are only as meaningful as the approved target
        definition and the data behind them; on synthetic data they prove the mechanics, nothing else.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

METHOD = "split_conformal_abs_residual"
NOMINAL = 0.80
TOLERANCE = 0.05
REQUIRED_HORIZONS = (1, 24)
MIN_TEST_FOLDS = 3
MIN_CALIBRATION_PER_HORIZON = 100
MIN_TEST_POINTS_OVERALL = 200
MIN_TEST_POINTS_PER_REQUIRED_HORIZON = 50
OVER_COVERAGE_NOTE_MARGIN = 0.10


def conformal_quantile(scores: np.ndarray, alpha: float) -> float | None:
    """The ceil((n+1)(1-alpha))-th smallest score, or None when n is too small for that level (rank would exceed n)."""
    s = np.asarray(scores, dtype=float)
    s = s[np.isfinite(s)]
    n = int(len(s))
    if n == 0:
        return None
    rank = math.ceil((n + 1) * (1.0 - alpha))
    if rank > n:
        return None
    return float(np.sort(s)[rank - 1])


def wilson_interval(covered: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = covered / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def bounds(prediction: float, half_width: float) -> tuple[float, float]:
    """The published interval for one forecast; the lower bound never goes below zero."""
    return round(max(0.0, prediction - half_width), 3), round(prediction + half_width, 3)


def calibrate(frame: pd.DataFrame, alpha: float) -> dict[int, dict[str, Any]]:
    """Per-horizon half-widths from ALL out-of-fold errors in `frame` (columns: horizon, y, pred_candidate)."""
    out: dict[int, dict[str, Any]] = {}
    err = (frame["y"].astype(float) - frame["pred_candidate"].astype(float)).abs()
    for h, grp in err.groupby(frame["horizon"]):
        q = conformal_quantile(grp.to_numpy(), alpha)
        out[int(h)] = {
            "n": int(grp.notna().sum()),
            "half_width_mw": None if q is None else round(q, 4),
        }
    return out


def forward_coverage(frame: pd.DataFrame, alpha: float) -> dict[str, Any]:
    """Score each fold with half-widths calibrated ONLY on earlier folds (fold indices are chronological)."""
    folds = sorted(int(f) for f in frame["fold"].unique())
    per_h: dict[int, dict[str, float]] = {}
    per_fold: list[dict[str, Any]] = []
    for k in folds[1:]:
        calib = calibrate(frame[frame["fold"] < k], alpha)
        test = frame[frame["fold"] == k]
        n = covered = 0
        for h, grp in test.groupby("horizon"):
            hw = calib.get(int(h), {}).get("half_width_mw")
            if hw is None:
                continue
            lo = np.maximum(0.0, grp["pred_candidate"].to_numpy(float) - hw)
            hi = grp["pred_candidate"].to_numpy(float) + hw
            y = grp["y"].to_numpy(float)
            c = int(((y >= lo) & (y <= hi)).sum())
            acc = per_h.setdefault(int(h), {"n": 0, "covered": 0, "width_sum": 0.0})
            acc["n"] += len(grp)
            acc["covered"] += c
            acc["width_sum"] += float((hi - lo).sum())
            n, covered = n + len(grp), covered + c
        per_fold.append({"fold": k, "n": n, "coverage": round(covered / n, 4) if n else None})
    total_n = int(sum(v["n"] for v in per_h.values()))
    total_c = int(sum(v["covered"] for v in per_h.values()))
    ci = wilson_interval(total_c, total_n)
    return {
        "n_test_folds": len(per_fold),
        "n_test_points": total_n,
        "coverage": round(total_c / total_n, 4) if total_n else None,
        "coverage_ci95": None if ci is None else [round(ci[0], 4), round(ci[1], 4)],
        "mean_width_mw": round(sum(v["width_sum"] for v in per_h.values()) / total_n, 3)
        if total_n
        else None,
        "by_horizon": [
            {
                "horizon": h,
                "n": int(v["n"]),
                "coverage": round(v["covered"] / v["n"], 4) if v["n"] else None,
                "coverage_ci95": [
                    None if x is None else round(x, 4)
                    for x in (wilson_interval(int(v["covered"]), int(v["n"])) or (None, None))
                ],
                "mean_width_mw": round(v["width_sum"] / v["n"], 3) if v["n"] else None,
            }
            for h, v in sorted(per_h.items())
        ],
        "by_fold": per_fold,
    }


def publishability(
    calibration: dict[int, dict[str, Any]],
    forward: dict[str, Any],
    horizons: tuple[int, ...],
    nominal: float,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    floor = nominal - TOLERANCE
    if forward["n_test_folds"] < MIN_TEST_FOLDS:
        reasons.append(
            f"only {forward['n_test_folds']} later fold(s) to test on (need {MIN_TEST_FOLDS}; coverage from so few weeks is not trustworthy)"
        )
    elif forward["n_test_points"] < MIN_TEST_POINTS_OVERALL:
        reasons.append(
            f"only {forward['n_test_points']} held-out points (need {MIN_TEST_POINTS_OVERALL})"
        )
    if forward["coverage"] is not None and forward["coverage"] < floor:
        reasons.append(
            f"measured coverage {forward['coverage']:.1%} is below {floor:.0%} (nominal {nominal:.0%} minus {TOLERANCE:.0%})"
        )
    required = [h for h in REQUIRED_HORIZONS if h in horizons]
    if not required:
        reasons.append("none of the product horizons (1 h, 24 h) was evaluated")
    by_h = {row["horizon"]: row for row in forward["by_horizon"]}
    for h in required:
        row = by_h.get(h)
        if row is None or row["n"] < MIN_TEST_POINTS_PER_REQUIRED_HORIZON:
            reasons.append(
                f"horizon {h}: fewer than {MIN_TEST_POINTS_PER_REQUIRED_HORIZON} held-out points"
            )
        elif row["coverage"] is not None and row["coverage"] < floor:
            reasons.append(
                f"horizon {h}: measured coverage {row['coverage']:.1%} is below {floor:.0%}"
            )
        cal = calibration.get(h, {})
        if cal.get("half_width_mw") is None or cal.get("n", 0) < MIN_CALIBRATION_PER_HORIZON:
            reasons.append(
                f"horizon {h}: fewer than {MIN_CALIBRATION_PER_HORIZON} calibration errors"
            )
    return (not reasons), reasons


def interval_report(
    frame: pd.DataFrame, horizons: tuple[int, ...], nominal: float = NOMINAL
) -> dict[str, Any]:
    """The `intervals` section stored with a model version's evaluation.

    `frame` holds the out-of-fold rows of the rolling-origin evaluation: fold, horizon, y, pred_candidate."""
    if not 0.5 <= nominal < 1.0:
        raise ValueError("nominal level must be in [0.5, 1)")
    alpha = round(1.0 - nominal, 6)
    clean = frame[
        np.isfinite(frame["y"].astype(float)) & np.isfinite(frame["pred_candidate"].astype(float))
    ]
    calibration = calibrate(clean, alpha)
    forward = forward_coverage(clean, alpha)
    ok, reasons = publishability(calibration, forward, tuple(horizons), nominal)
    notes: list[str] = []
    if (
        forward["coverage"] is not None
        and forward["coverage"] > nominal + OVER_COVERAGE_NOTE_MARGIN
    ):
        notes.append(
            f"intervals are conservative: measured coverage {forward['coverage']:.1%} exceeds the nominal {nominal:.0%}"
        )
    return {
        "method": METHOD,
        "nominal": nominal,
        "alpha": alpha,
        "rule": {
            "tolerance": TOLERANCE,
            "required_horizons": list(REQUIRED_HORIZONS),
            "min_test_folds": MIN_TEST_FOLDS,
            "min_calibration_per_horizon": MIN_CALIBRATION_PER_HORIZON,
            "min_test_points_overall": MIN_TEST_POINTS_OVERALL,
            "min_test_points_per_required_horizon": MIN_TEST_POINTS_PER_REQUIRED_HORIZON,
        },
        "calibration": {str(h): v for h, v in sorted(calibration.items())},
        "forward_evaluation": forward,
        "publishable": ok,
        "reasons": reasons,
        "notes": notes,
    }


def interval_for(
    report: dict[str, Any] | None, horizon: int, predicted: float
) -> tuple[float, float, float] | None:
    """(lower, upper, level) for one forecast, or None. Only a report that PASSED the gate may produce bounds."""
    if not report or report.get("method") != METHOD or report.get("publishable") is not True:
        return None
    cal = (report.get("calibration") or {}).get(str(int(horizon)))
    half = None if not cal else cal.get("half_width_mw")
    level = report.get("nominal")
    if half is None or not isinstance(half, (int, float)) or not math.isfinite(half) or half < 0:
        return None
    if (
        not isinstance(level, (int, float))
        or not 0.5 <= level < 1.0
        or not math.isfinite(predicted)
    ):
        return None
    lower, upper = bounds(predicted, float(half))
    return lower, upper, float(level)


def bounds_for_insert(
    enabled: bool, report: dict[str, Any] | None, horizon: int, predicted: float
) -> dict[str, float | None]:
    """The lo/up/lv values for one forecast row: all None unless intervals are switched ON *and* the model's own evaluation passed
    the publication rule. `predicted` must be the value that is stored (already rounded) so that lower <= predicted <= upper holds."""
    none: dict[str, float | None] = {"lo": None, "up": None, "lv": None}
    if not enabled:
        return none
    found = interval_for(report, horizon, predicted)
    if found is None:
        return none
    lower, upper, level = found
    return {"lo": lower, "up": upper, "lv": level}
