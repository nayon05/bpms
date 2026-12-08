// View model for the scheduled drift monitoring card on the Pipeline status screen (backend app/ml/drift_check.py, app/features/forecasting/monitoring.py).
// Pure: no React. The server decides what happened; this only presents it, and it never trusts the payload:
//  * `state` describes whether the CHECK can be relied on (never run / ok / stale / failed). It is shown separately from the findings, so
//    an empty list of findings is never presented as healthy monitoring.
//  * Only a finding whose severity is exactly "warning" creates an advisory warning. A row's status alone never does, and unknown severities,
//    unknown statuses and malformed rows are quiet notes (or dropped), never alarms.
import type { DriftFinding, DriftModelRow, DriftMonitoring } from "../api/types.ts";
import { splitDrift } from "./drift.ts";
import { formatDateTime, relativeAge } from "./format.ts";

const DASH = "\u2014";

export type DriftTone = "warning" | "info";
export type DriftCardState = "unavailable" | "never_run" | "ok" | "stale" | "failed";

const STATUS_LABEL: Record<string, string> = {
  DRIFT_DETECTED: "Advisory warning",
  NO_DRIFT: "No drift detected",
  INSUFFICIENT_LIVE_DATA: "Not enough live data to assess",
  NO_SCORED_FORECASTS: "No scored forecasts to assess",
  NO_TRAINING_BASELINE: "No training evaluation stored",
  NO_TRAINING_RANGE: "No training range to compare with",
  CHECK_FAILED: "Check could not be completed",
};
/** Results that mean the model WAS compared with its training behaviour. Everything else is "not assessed". */
const ASSESSED = new Set(["DRIFT_DETECTED", "NO_DRIFT"]);

export function driftStatusLabel(status: string): string {
  return STATUS_LABEL[status] ?? "Unrecognised result";
}

export interface DriftRowView {
  key: string;
  model: string;
  pbs: string;
  label: string;
  assessed: boolean;
  scored: string;
  warnings: DriftFinding[];
  notes: DriftFinding[];
  error: string | null;
}

export interface DriftCardView {
  state: DriftCardState;
  tone: DriftTone;
  heading: string;
  text: string;
  lastSuccess: string;
  lastSuccessAbsolute: string;
  checkLine: string | null;
  summary: string | null;
  truncated: string | null;
  rows: DriftRowView[];
  warningRows: DriftRowView[];
  advisory: string;
}

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);

const ADVISORY_FALLBACK =
  "Drift findings are advisory monitoring signals. They never change a model's status, block forecasts, promote or retrain a model, and are not acceptance criteria.";

function cleanFinding(f: unknown, modelId: number): DriftFinding | null {
  if (!isObj(f) || typeof f.code !== "string") return null;
  return {
    code: f.code, severity: typeof f.severity === "string" ? f.severity : "info", model_version_id: num(f.model_version_id) ?? modelId,
    message: typeof f.message === "string" ? f.message : "", observed: num(f.observed), expected: num(f.expected), n: num(f.n),
  };
}

/** A malformed row is dropped (returns null) rather than guessed at. */
export function rowView(r: unknown): DriftRowView | null {
  if (!isObj(r)) return null;
  const id = num(r.model_version_id);
  if (id === null || typeof r.result_status !== "string") return null;
  const findings = Array.isArray(r.findings) ? r.findings.map((f) => cleanFinding(f, id)).filter((f): f is DriftFinding => f !== null) : [];
  const { warnings, notes } = splitDrift(findings);
  const matched = num(r.n_matched);
  const total = num(r.n_forecasts);
  return {
    key: `${id}`, model: `Model #${id}`, pbs: num(r.pbs_id) === null ? DASH : `PBS #${num(r.pbs_id)}`,
    label: driftStatusLabel(r.result_status), assessed: ASSESSED.has(r.result_status),
    scored: matched === null ? DASH : total === null ? `${matched}` : `${matched} of ${total}`,
    warnings, notes, error: typeof r.error === "string" && r.error ? r.error : null,
  };
}

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

export function driftCardView(d: DriftMonitoring | null | undefined, asOf: string): DriftCardView {
  const base = { rows: [], warningRows: [], summary: null, truncated: null, checkLine: null, lastSuccess: "No successful check recorded",
    lastSuccessAbsolute: DASH, advisory: ADVISORY_FALLBACK };
  if (!isObj(d) || typeof d.state !== "string") {
    return { ...base, state: "unavailable", tone: "info", heading: "Drift monitoring status unavailable",
      text: "This server did not report scheduled drift monitoring, so nothing can be said about model drift here." };
  }
  const ok = typeof d.last_success_at === "string";
  const lastSuccess = ok ? relativeAge(d.last_success_at as string, new Date(asOf)) : base.lastSuccess;
  const lastSuccessAbsolute = ok ? formatDateTime(d.last_success_at as string) : DASH;
  const rows = (Array.isArray(d.models) ? d.models : []).map(rowView).filter((r): r is DriftRowView => r !== null);
  const warningRows = rows.filter((r) => r.warnings.length > 0);
  const notAssessed = rows.filter((r) => !r.assessed).length;
  const checked = num(d.models_checked) ?? rows.length;
  const noDrift = rows.filter((r) => r.assessed && r.warnings.length === 0).length;
  const shared = {
    lastSuccess, lastSuccessAbsolute, rows, warningRows,
    advisory: typeof d.advisory_note === "string" && d.advisory_note ? d.advisory_note : ADVISORY_FALLBACK,
    checkLine: typeof d.check_date === "string" && isObj(d.window)
      ? `Latest check: ${d.check_date}, looking at forecasts for ${String(d.window.start)} to ${String(d.window.end)}.` : null,
    summary: rows.length === 0 && checked === 0 ? null
      : `${plural(checked, "model")} checked: ${warningRows.length} with advisory warnings, ${noDrift} with no drift detected, ${notAssessed} not assessed.`,
    truncated: checked > rows.length && rows.length > 0 ? `Showing ${rows.length} of ${checked} models, advisory warnings first.` : null,
  };
  const failedRows = rows.filter((r) => r.error !== null).length;
  switch (d.state) {
    case "NEVER_RUN":
      return { ...shared, state: "never_run", tone: "info", heading: "Drift checks have not run yet",
        text: "No scheduled drift check has run, so no model has been checked. The absence of warnings means nothing until one has." };
    case "FAILED":
      return { ...shared, state: "failed", tone: "warning", heading: "The latest drift check failed",
        text: `The latest scheduled drift check failed${typeof d.last_job_error === "string" && d.last_job_error ? ` (${d.last_job_error})` : ""}. `
          + "Model drift is not being monitored right now; any results below are from an earlier check." };
    case "STALE":
      return { ...shared, state: "stale", tone: "warning", heading: "Drift check results are out of date",
        text: `No scheduled drift check has succeeded within ${plural(num(d.stale_after_hours) ?? 0, "hour")}. Results below may be out of date.` };
    case "OK":
      return { ...shared, state: "ok", tone: warningRows.length > 0 || failedRows > 0 ? "warning" : "info",
        heading: warningRows.length > 0 ? "Advisory drift warnings" : "Scheduled drift check",
        text: warningRows.length > 0
          ? `${plural(warningRows.length, "model")} show${warningRows.length === 1 ? "s" : ""} advisory drift warnings in the latest check. These are signals to review, not verdicts.`
          : "The latest scheduled check raised no advisory warnings. Models marked \"not assessed\" were not compared with their training behaviour." };
    default:
      return { ...shared, state: "unavailable", tone: "info", heading: "Drift monitoring status unavailable",
        text: "The server reported a drift monitoring state this screen does not recognise, so nothing can be said about model drift here." };
  }
}

export type { DriftModelRow };
