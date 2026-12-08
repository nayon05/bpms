// Pure helpers for the Models screen: evaluation view models, action availability, and parsing of the server's
// promotion-failure message. No React; verified by node:test.
import type { EvaluationSummary, ModelOut } from "../api/types.ts";
import { formatPct, formatRatioPct, prettyEnum } from "./format.ts";
import { can, PERM, type CurrentUser } from "./permissions.ts";

const DASH = "\u2014";

export type ModelAction = "PROMOTE" | "ROLLBACK" | "REJECT";

/**
 * Which registry actions the UI may OFFER for a model. Mirrors registry_service.py (promote/reject: CANDIDATE only;
 * rollback: the ACTIVE model that supersedes an earlier version). Convenience only: the server re-checks everything.
 */
export function modelActions(model: Pick<ModelOut, "status" | "supersedes_id">, user: CurrentUser | null | undefined): ModelAction[] {
  if (!can(user, PERM.FORECAST_PROMOTE)) return [];
  if (model.status === "CANDIDATE") return ["PROMOTE", "REJECT"];
  if (model.status === "ACTIVE" && model.supersedes_id !== null) return ["ROLLBACK"];
  return [];
}

/** Server rule for rejection: at least 5 non-blank characters (schemas.py min_length=5, service strips). */
export const REJECT_REASON_MIN = 5;
export const REJECT_REASON_MAX = 500;

export function validateRejectReason(text: string): string | null {
  const t = text.trim();
  if (t.length < REJECT_REASON_MIN) return `Enter a reason of at least ${REJECT_REASON_MIN} characters`;
  if (text.length > REJECT_REASON_MAX) return `Must be at most ${REJECT_REASON_MAX} characters`;
  return null;
}

// ---------------------------------------------------------------- evaluation view model

export type ImprovementTone = "better" | "worse" | "unknown";

export interface HorizonCard {
  horizon: 1 | 24;
  title: string;
  available: boolean;
  n: string;
  wape: string;
  mae: string;
  improvement: string;
  tone: ImprovementTone;
}

/** Positive improvement = candidate WAPE is lower than the strongest baseline's (backend `_improvement`). */
export function improvementTone(pct: number | null | undefined): ImprovementTone {
  if (pct === null || pct === undefined || !Number.isFinite(pct)) return "unknown";
  return pct >= 0 ? "better" : "worse";
}

export function formatImprovement(pct: number | null | undefined): string {
  if (pct === null || pct === undefined || !Number.isFinite(pct)) return DASH;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${formatPct(pct, 1)}`;
}

/** Always two cards (1 h and 24 h), with dashes (never zeros) for anything the evaluation did not produce. */
export function horizonCards(summary: EvaluationSummary | null | undefined): HorizonCard[] {
  const make = (horizon: 1 | 24, h: EvaluationSummary["horizon_1"] | undefined): HorizonCard => ({
    horizon,
    title: horizon === 1 ? "Next hour" : "24 hours ahead",
    available: !!h,
    n: h ? String(h.n) : DASH,
    wape: h ? formatRatioPct(h.wape) : DASH,
    mae: h && h.mae !== null ? `${h.mae.toFixed(2)} MW` : DASH,
    improvement: formatImprovement(h?.improvement_vs_best_baseline_pct),
    tone: improvementTone(h?.improvement_vs_best_baseline_pct),
  });
  return [make(1, summary?.horizon_1), make(24, summary?.horizon_24)];
}

export interface OverallRow { label: string; value: string }

export function overallRows(summary: EvaluationSummary | null | undefined): OverallRow[] {
  if (!summary) return [];
  const c = summary.candidate;
  return [
    { label: "Candidate WAPE", value: formatRatioPct(c.wape) },
    { label: "Candidate MAE", value: c.mae === null ? DASH : `${c.mae.toFixed(2)} MW` },
    { label: "Candidate RMSE", value: c.rmse === null ? DASH : `${c.rmse.toFixed(2)} MW` },
    { label: "Bias (% of mean actual)", value: formatPct(c.bias_pct, 1) },
    { label: "Strongest baseline", value: summary.best_baseline ? prettyEnum(summary.best_baseline) : DASH },
    { label: "Improvement over that baseline", value: formatImprovement(summary.improvement_vs_best_baseline_pct) },
    { label: "Evaluation folds", value: summary.n_folds_used === null ? DASH : String(summary.n_folds_used) },
    { label: "Test rows", value: summary.test_rows === null ? DASH : String(summary.test_rows) },
    { label: "History span (days)", value: summary.span_days === null ? DASH : String(summary.span_days) },
  ];
}

// ---------------------------------------------------------------- promotion failure message

export interface AcceptanceFailure {
  check: string;
  label: string;
  observed: string;
  required: string;
}

const PREFIX = "Acceptance criteria not met: ";

export function describeCheck(check: string): string {
  const horizon = /^improvement_at_horizon_(\d+)_pct$/.exec(check);
  if (horizon) return `WAPE improvement at the ${horizon[1]}-hour horizon (%)`;
  switch (check) {
    case "folds_used": return "Evaluation folds used";
    case "test_rows": return "Test rows";
    case "overall_improvement_vs_strongest_baseline_pct": return "Overall WAPE improvement over the strongest baseline (%)";
    case "abs_bias_pct": return "Absolute bias (% of mean actual)";
    case "baseline_comparison_available": return "A WAPE comparison against a baseline exists";
    case "evaluated": return "The evaluation produced a report";
    default: return prettyEnum(check);
  }
}

function shown(raw: string): string {
  const t = raw.trim();
  return t === "None" || t === "" ? DASH : t;
}

/**
 * The 409 for a failed promotion carries only a flat message:
 *   "Acceptance criteria not met: check (observed X, required Y); check2 (observed ..., required ...)"
 * Returns null when the message is not of that kind, and [] when it is but no check could be parsed
 * (callers should then show the raw message).
 */
export function parseAcceptanceFailure(message: string): AcceptanceFailure[] | null {
  if (!message.startsWith(PREFIX)) return null;
  const body = message.slice(PREFIX.length);
  const out: AcceptanceFailure[] = [];
  const re = /(\w+) \(observed (.*?), required (.*?)\)(?:; |$)/g;
  for (let m = re.exec(body); m !== null; m = re.exec(body)) {
    const [, check, observed, required] = m;
    if (check === undefined || observed === undefined || required === undefined) continue;
    out.push({ check, label: describeCheck(check), observed: shown(observed), required: shown(required) });
  }
  return out;
}

// ---------------------------------------------------------------- status presentation (tones live in components/ui/Badge)

export function archiveReasonText(reason: string | null | undefined): string {
  if (!reason) return DASH;
  switch (reason) {
    case "SUPERSEDED": return "Replaced by a newer promoted model";
    case "ROLLED_BACK": return "Rolled back to the previous version";
    default: return reason;
  }
}
