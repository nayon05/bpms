"""Model drift assessment (PURE: plain dicts in, plain dicts out; no database, no settings, no clock).

Question answered: is a model's LIVE behaviour, over a recent window, outside what its own training-time evaluation led us to expect?
It is monitoring, not a verdict and not a promotion rule: findings are advisory, never change a model's status, and never block a forecast.

Reference values come from the model's stored evaluation, not from fixed constants:
* error      the per-fold candidate WAPE (one test week each) gives the range of "normal" weeks. A live window is flagged only when its WAPE
             exceeds the WORST training week by more than `wape_margin`; comparing with a pooled mean would flag ordinary week-to-week variation.
* bias       the pooled training bias (percent of the mean actual); flagged when the live bias differs by more than `bias_shift_points`.
* coverage   the nominal level of the model's published intervals; flagged when live coverage is below it by more than `coverage_tolerance`.

Honesty rules: with fewer than `min_matched` live matched forecasts nothing is assessed (an INSUFFICIENT_LIVE_DATA note, never a finding);
fewer than `min_training_folds` training weeks means there is no range to compare with (a note); a metric that is undefined is skipped.
The thresholds are monitoring defaults, configurable, and documented in docs/ml-pipeline.md; they are not business acceptance criteria.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

WARNING = "warning"
INFO = "info"


@dataclass(frozen=True)
class DriftPolicy:
    min_matched: int = 168  # about a week of hourly forecasts for one horizon
    wape_margin: float = 0.25  # live WAPE > worst training week * (1 + margin) is flagged
    min_training_folds: int = 3  # training weeks needed to know what a normal week looks like
    bias_shift_points: float = 5.0  # |live bias% - training bias%| in percentage points
    coverage_tolerance: float = 0.10  # live coverage < nominal - tolerance
    min_interval_points: int = 100  # bounded live forecasts needed before coverage is judged

    def problems(self) -> list[str]:
        out: list[str] = []
        if self.min_matched < 24:
            out.append("min_matched must be at least 24 (a day of hourly forecasts)")
        if not 0 <= self.wape_margin <= 5:
            out.append("wape_margin must be within 0..5")
        if self.min_training_folds < 2:
            out.append("min_training_folds must be at least 2")
        if not 0 < self.bias_shift_points <= 100:
            out.append("bias_shift_points must be within (0, 100]")
        if not 0 <= self.coverage_tolerance <= 0.5:
            out.append("coverage_tolerance must be within 0..0.5")
        if self.min_interval_points < 30:
            out.append("min_interval_points must be at least 30")
        return out


_EPS = 1e-9


def _above(value: float, limit: float) -> bool:
    """Strictly greater, immune to float noise (0.8 - 0.1 is 0.7000000000000001): a value exactly at the limit is not beyond it."""
    return value > limit + _EPS


def _below(value: float, limit: float) -> bool:
    return value < limit - _EPS


def _finite(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _finding(
    code: str,
    severity: str,
    model_id: int,
    message: str,
    observed: float | None,
    expected: float | None,
    n: int | None,
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "model_version_id": model_id,
        "message": message,
        "observed": observed,
        "expected": expected,
        "n": n,
    }


def assess_model(
    model_version_id: int,
    evaluation: Mapping[str, Any] | None,
    live: dict[str, Any] | None,
    policy: DriftPolicy = DriftPolicy(),
) -> list[dict[str, Any]]:
    """`live` is the accuracy group for the model over ALL its horizons (horizon_hours is None); `evaluation` is its stored evaluation."""
    mid = model_version_id
    if not isinstance(evaluation, dict) or not evaluation:
        return [
            _finding(
                "NO_TRAINING_BASELINE",
                INFO,
                mid,
                "This model has no stored evaluation, so its live behaviour cannot be compared with training.",
                None,
                None,
                None,
            )
        ]
    n = int(live.get("n_matched") or 0) if live else 0
    if live is None or n < policy.min_matched:
        return [
            _finding(
                "INSUFFICIENT_LIVE_DATA",
                INFO,
                mid,
                f"Only {n} scored forecast(s) in this window (need {policy.min_matched}); drift cannot be assessed yet.",
                float(n),
                float(policy.min_matched),
                n,
            )
        ]
    out: list[dict[str, Any]] = []

    folds = [
        w
        for w in (
            _finite(f.get("candidate_wape"))
            for f in (evaluation.get("per_fold") or [])
            if isinstance(f, dict)
        )
        if w is not None
    ]
    live_wape = _finite(live.get("wape"))
    if len(folds) < policy.min_training_folds:
        out.append(
            _finding(
                "NO_TRAINING_RANGE",
                INFO,
                mid,
                f"Only {len(folds)} training week(s) were evaluated (need {policy.min_training_folds}), so there is no normal range to compare error with.",
                None,
                None,
                len(folds),
            )
        )
    elif live_wape is not None:
        worst = max(folds)
        folds_sorted = sorted(folds)
        median = (
            folds_sorted[len(folds_sorted) // 2]
            if len(folds_sorted) % 2
            else (folds_sorted[len(folds_sorted) // 2 - 1] + folds_sorted[len(folds_sorted) // 2])
            / 2
        )
        if _above(live_wape, worst * (1 + policy.wape_margin)):
            out.append(
                _finding(
                    "WAPE_ABOVE_TRAINING_RANGE",
                    WARNING,
                    mid,
                    f"Live WAPE {live_wape:.1%} is more than {policy.wape_margin:.0%} above the worst training week ({worst:.1%}; typical week {median:.1%}), over {n} scored forecasts.",
                    live_wape,
                    worst,
                    n,
                )
            )

    base_bias = (
        _finite((evaluation.get("candidate") or {}).get("bias_pct"))
        if isinstance(evaluation.get("candidate"), dict)
        else None
    )
    live_bias = _finite(live.get("bias_pct"))
    if (
        base_bias is not None
        and live_bias is not None
        and _above(abs(live_bias - base_bias), policy.bias_shift_points)
    ):
        out.append(
            _finding(
                "BIAS_SHIFT",
                WARNING,
                mid,
                f"Live bias is {live_bias:+.1f}% against {base_bias:+.1f}% in training (a shift of {abs(live_bias - base_bias):.1f} points), over {n} scored forecasts.",
                live_bias,
                base_bias,
                n,
            )
        )

    intervals = evaluation.get("intervals")
    nominal = _finite(intervals.get("nominal")) if isinstance(intervals, dict) else None
    n_iv = int(live.get("n_interval") or 0)
    live_cov = _finite(live.get("interval_coverage"))
    if (
        nominal is not None
        and 0.5 <= nominal < 1
        and live_cov is not None
        and n_iv >= policy.min_interval_points
        and _below(live_cov, nominal - policy.coverage_tolerance)
    ):
        out.append(
            _finding(
                "INTERVAL_COVERAGE_LOW",
                WARNING,
                mid,
                f"Live interval coverage is {live_cov:.1%} against a nominal {nominal:.0%} (more than {policy.coverage_tolerance:.0%} below), over {n_iv} bounded forecasts.",
                live_cov,
                nominal,
                n_iv,
            )
        )
    return out


def assess_groups(
    groups: list[dict[str, Any]],
    evaluations: Mapping[int, Mapping[str, Any] | None],
    policy: DriftPolicy = DriftPolicy(),
) -> list[dict[str, Any]]:
    """One assessment per model that appears in the accuracy groups, using each model's overall (all-horizon) group."""
    overall = {int(g["model_version_id"]): g for g in groups if g.get("horizon_hours") is None}
    ids = sorted({int(g["model_version_id"]) for g in groups})
    result: list[dict[str, Any]] = []
    for mid in ids:
        result += assess_model(mid, evaluations.get(mid), overall.get(mid), policy)
    return result
