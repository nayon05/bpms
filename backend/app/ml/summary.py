"""Compact summaries of stored evaluation reports (PURE)."""

from typing import Any


def summarize_evaluation(ev: dict[str, Any] | None) -> dict[str, Any] | None:
    if not ev or "candidate" not in ev:
        return None
    best = ev.get("best_baseline")
    by_h = {row["horizon"]: row for row in ev.get("by_horizon", [])}

    def at(h: int) -> dict[str, Any] | None:
        row = by_h.get(h)
        if row is None:
            return None
        return {
            "horizon": h,
            "n": row["n"],
            "wape": row["candidate"]["wape"],
            "mae": row["candidate"]["mae"],
            "improvement_vs_best_baseline_pct": row["baselines"][best]["relative_improvement_pct"]
            if best
            else None,
        }

    return {
        "candidate": ev["candidate"],
        "best_baseline": best,
        "improvement_vs_best_baseline_pct": ev["comparison"][best]["relative_improvement_pct"]
        if best
        else None,
        "n_folds_used": ev.get("n_folds_used"),
        "test_rows": ev.get("test_rows"),
        "span_days": ev.get("data", {}).get("span_days"),
        "horizon_1": at(1),
        "horizon_24": at(24),
        "limitations": ev.get("limitations", []),
    }
