"""Promotion acceptance criteria (PURE). Deliberately NO defaults: the business has not defined them (open decision #10).

A model may only be promoted (Phase 9) when evaluate_acceptance() passes for criteria that were recorded explicitly.
"""

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class AcceptanceCriteria:
    min_relative_wape_improvement_pct: (
        float  # over the strongest seasonal baseline, overall AND at required horizons
    )
    max_abs_bias_pct: float  # |mean(pred - actual) / mean(actual)| * 100
    min_folds: int
    min_test_rows: int
    required_horizons: tuple[
        int, ...
    ]  # e.g. (1, 24): each must individually meet the improvement bar


def _check(name: str, passed: bool, observed: Any, required: Any) -> dict[str, Any]:
    return {"check": name, "passed": bool(passed), "observed": observed, "required": required}


def evaluate_acceptance(report: dict[str, Any], c: AcceptanceCriteria) -> dict[str, Any]:
    if "skipped" in report:
        return {
            "passed": False,
            "checks": [_check("evaluated", False, report["skipped"], "an evaluation report")],
            "criteria": asdict(c),
        }
    checks = [
        _check(
            "folds_used", report["n_folds_used"] >= c.min_folds, report["n_folds_used"], c.min_folds
        ),
        _check(
            "test_rows",
            report["test_rows"] >= c.min_test_rows,
            report["test_rows"],
            c.min_test_rows,
        ),
    ]
    best = report["best_baseline"]
    if best is None:
        checks.append(
            _check("baseline_comparison_available", False, None, "WAPE-defined comparison")
        )
    else:
        overall = report["comparison"][best]["relative_improvement_pct"]
        checks.append(
            _check(
                "overall_improvement_vs_strongest_baseline_pct",
                overall is not None and overall >= c.min_relative_wape_improvement_pct,
                overall,
                c.min_relative_wape_improvement_pct,
            )
        )
        by_h = {row["horizon"]: row for row in report["by_horizon"]}
        for h in c.required_horizons:
            row = by_h.get(h)
            imp = None if row is None else row["baselines"][best]["relative_improvement_pct"]
            checks.append(
                _check(
                    f"improvement_at_horizon_{h}_pct",
                    imp is not None and imp >= c.min_relative_wape_improvement_pct,
                    imp,
                    c.min_relative_wape_improvement_pct,
                )
            )
    bias = report["candidate"]["bias_pct"]
    checks.append(
        _check(
            "abs_bias_pct",
            bias is not None and abs(bias) <= c.max_abs_bias_pct,
            bias,
            c.max_abs_bias_pct,
        )
    )
    return {"passed": all(k["passed"] for k in checks), "checks": checks, "criteria": asdict(c)}


def evaluate_acceptance_all(
    dataset_report: dict[str, Any], c: AcceptanceCriteria
) -> dict[str, Any]:
    """Every evaluated PBS must pass; an empty or fully skipped dataset never passes."""
    per = {pid: evaluate_acceptance(r, c) for pid, r in dataset_report["pbs"].items()}
    return {"all_passed": bool(per) and all(v["passed"] for v in per.values()), "per_pbs": per}
