// Pure helpers for the anomaly-flag screen: filters <-> URL, plain-words descriptions, review form.
// A flag is a statistical prompt for a person to look at, never a statement that a value is wrong; the wording
// here says "unusual" and "repeated", not "error". No React; verified by node:test.
import type { Anomaly } from "../api/types.ts";
import { isValidDay } from "./dates.ts";
import { can, PERM, type CurrentUser } from "./permissions.ts";

export const ANOMALY_STATUSES = ["OPEN", "DISMISSED", "CONFIRMED"] as const;
export const ANOMALY_RULES = ["SPIKE", "FLAT_RUN"] as const;
// loss_mw is scanned since 2026-12-10; demand_mw is no longer scanned but flags stored before then can still be filtered.
export const ANOMALY_MEASURES = ["received_from_grid_mw", "local_generation_mw", "loadshed_mw", "loss_mw", "demand_mw"] as const;
export type AnomalyStatus = (typeof ANOMALY_STATUSES)[number];
export type AnomalyRule = (typeof ANOMALY_RULES)[number];
export type AnomalyMeasure = (typeof ANOMALY_MEASURES)[number];
export type ReviewOutcome = "DISMISSED" | "CONFIRMED";
export const NOTE_MIN = 3;
export const NOTE_MAX = 1000;
const DASH = "\u2014";

export const MEASURE_LABELS: Record<AnomalyMeasure, string> = {
  received_from_grid_mw: "Received from grid",
  local_generation_mw: "Local generation",
  loadshed_mw: "Load-shedding",
  loss_mw: "Loss",
  demand_mw: "Demand (older flags only)",
};
export const RULE_LABELS: Record<AnomalyRule, string> = { SPIKE: "Unusual value", FLAT_RUN: "Repeated value" };

/** Unknown values are shown exactly as the server sent them; nothing is invented. */
export const measureLabel = (m: string): string => (MEASURE_LABELS as Record<string, string>)[m] ?? m;
export const ruleLabel = (r: string): string => (RULE_LABELS as Record<string, string>)[r] ?? r;

function mw(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return DASH;
  const n = Number(value);
  return Number.isFinite(n) ? `${n.toFixed(3)} MW` : DASH;
}

/** One plain sentence about what was flagged. */
export function describeAnomaly(a: Pick<Anomaly, "measure" | "rule" | "observed" | "expected" | "score" | "detail">): string {
  const what = measureLabel(a.measure);
  if (a.rule === "FLAT_RUN") {
    const hours = Number(a.detail["hours"] ?? a.score);
    const span = Number.isFinite(hours) && hours > 0 ? `${hours} hours in a row` : "for a long time";
    return `${what} stayed at ${mw(a.observed)} ${span}.`;
  }
  const direction = a.detail["direction"] === "high" ? "higher" : a.detail["direction"] === "low" ? "lower" : "different";
  return `${what} was ${mw(a.observed)}, ${direction} than usual for this hour (typically about ${mw(a.expected)}).`;
}

export const STATUS_TONE: Record<AnomalyStatus, "warn" | "neutral" | "bad"> = { OPEN: "warn", DISMISSED: "neutral", CONFIRMED: "bad" };
export const statusTone = (s: string): "warn" | "neutral" | "bad" => (STATUS_TONE as Record<string, "warn" | "neutral" | "bad">)[s] ?? "neutral";

// ---- filters <-> URL ---------------------------------------------------------------------------------------

export interface AnomalyFilters {
  status: AnomalyStatus | "ALL";
  rule: AnomalyRule | "";
  measure: AnomalyMeasure | "";
  pbsId: number | null;
  dateFrom: string;
  dateTo: string;
}
/** Triage starts from what still needs a decision. */
export const DEFAULT_FILTERS: AnomalyFilters = { status: "OPEN", rule: "", measure: "", pbsId: null, dateFrom: "", dateTo: "" };

const oneOf = <T extends string>(options: readonly T[], v: string | null): T | null => (options as readonly string[]).includes(v ?? "") ? (v as T) : null;

/** URL values are never trusted: junk falls back to the default. */
export function readFilters(params: URLSearchParams): AnomalyFilters {
  const status = params.get("status");
  const pbs = params.get("pbs") ?? "";
  const day = (k: string) => { const v = params.get(k) ?? ""; return isValidDay(v) ? v : ""; };
  return {
    status: status === "ALL" ? "ALL" : (oneOf(ANOMALY_STATUSES, status) ?? DEFAULT_FILTERS.status),
    rule: oneOf(ANOMALY_RULES, params.get("rule")) ?? "",
    measure: oneOf(ANOMALY_MEASURES, params.get("measure")) ?? "",
    pbsId: /^\d+$/.test(pbs) && Number(pbs) >= 1 ? Number(pbs) : null,
    dateFrom: day("date_from"),
    dateTo: day("date_to"),
  };
}

/** Returns a new URLSearchParams with one filter changed; defaults are omitted and paging restarts. */
export function writeFilter(params: URLSearchParams, key: keyof AnomalyFilters, value: string): URLSearchParams {
  const next = new URLSearchParams(params);
  const name = { status: "status", rule: "rule", measure: "measure", pbsId: "pbs", dateFrom: "date_from", dateTo: "date_to" }[key];
  const isDefault = key === "status" ? value === DEFAULT_FILTERS.status : value === "";
  if (isDefault) next.delete(name); else next.set(name, value);
  next.delete("offset");
  return next;
}

export function filterProblem(f: AnomalyFilters): string | null {
  return f.dateFrom !== "" && f.dateTo !== "" && f.dateFrom > f.dateTo ? "The end date must not be before the start date." : null;
}

/** Query for GET /anomalies. "All statuses" sends no status at all. */
export function anomalyQuery(f: AnomalyFilters): Record<string, string | number> {
  const q: Record<string, string | number> = {};
  if (f.status !== "ALL") q["status"] = f.status;
  if (f.rule) q["rule"] = f.rule;
  if (f.measure) q["measure"] = f.measure;
  if (f.pbsId !== null) q["pbs_id"] = f.pbsId;
  if (f.dateFrom) q["date_from"] = f.dateFrom;
  if (f.dateTo) q["date_to"] = f.dateTo;
  return q;
}

// ---- review ------------------------------------------------------------------------------------------------

/** Only an OPEN flag can be reviewed (the server enforces it too), and only with the dedicated anomalies:review permission (not entries:approve). */
export function canReviewAnomaly(user: CurrentUser | null | undefined, a: Pick<Anomaly, "status">): boolean {
  return a.status === "OPEN" && can(user, PERM.ANOMALIES_REVIEW);
}

export interface ReviewForm { status: ReviewOutcome | ""; note: string }
export type ReviewResult =
  | { ok: true; body: { status: ReviewOutcome; note: string } }
  | { ok: false; errors: { status?: string; note?: string } };

/** Nothing is preselected: dismissing or confirming is a decision the reviewer makes explicitly. */
export function buildReview(form: ReviewForm): ReviewResult {
  const errors: { status?: string; note?: string } = {};
  if (form.status !== "DISMISSED" && form.status !== "CONFIRMED") errors.status = "Choose dismiss or confirm.";
  const note = form.note.trim();
  if (note.length < NOTE_MIN) errors.note = `Write a note of at least ${NOTE_MIN} characters.`;
  else if (note.length > NOTE_MAX) errors.note = `At most ${NOTE_MAX} characters.`;
  if (errors.status || errors.note || (form.status !== "DISMISSED" && form.status !== "CONFIRMED")) return { ok: false, errors };
  return { ok: true, body: { status: form.status, note } };
}

/** Friendly wording for the two review failures the user can act on; anything else returns null. */
export function reviewErrorMessage(err: { status: number } | null | undefined): string | null {
  if (!err) return null;
  if (err.status === 409) return "This flag was already reviewed by someone else. Reload the list to see their decision.";
  if (err.status === 404) return "This flag is no longer available to you.";
  return null;
}

export const DISCLAIMER =
  "These flags are statistical prompts, not proof that a value is wrong: a value can be unusual and still be correct " +
  "(a real outage, a holiday). Slots are shown as the hour label that was entered, because the hour convention " +
  "(hour-beginning or hour-ending) has not been decided yet.";
