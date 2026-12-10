// Pure helpers for the Target definitions screen and the data-quality explorer. Mirrors the backend's TargetCreate /
// TargetUpdate / ApproveRequest / RetireRequest / data-quality rules. No React; verified by node:test.
import type { DataQualityResponse, TargetDefinition } from "../api/types.ts";
import { ENTRY_STATUSES, FEEDER_AGGREGATIONS, HOUR_CONVENTIONS, LIMITS, SOURCE_SEMANTICS } from "../contract/generated.ts";
import { BUSINESS_TZ, checkRange, isValidDay } from "./dates.ts";
import { can, PERM, type CurrentUser } from "./permissions.ts";
import { buildTargetSpec, MEASURE_COLUMNS, OFFICIAL_DEMAND_TERMS, type MeasureColumn, type TargetSpec, type TermInput } from "./targetSpec.ts";

const DASH = "\u2014";

// ---------------------------------------------------------------- actions offered per status (the server re-checks)

export type TargetAction = "EDIT" | "DELETE" | "APPROVE" | "RETIRE" | "NEW_VERSION";

export function targetActions(target: Pick<TargetDefinition, "status">, user: CurrentUser | null | undefined): TargetAction[] {
  const out: TargetAction[] = [];
  const manage = can(user, PERM.FORECAST_TARGET_MANAGE);
  const approve = can(user, PERM.FORECAST_TARGET_APPROVE);
  if (target.status === "DRAFT") {
    if (manage) out.push("EDIT", "DELETE");
    if (approve) out.push("APPROVE");
  } else if (target.status === "APPROVED") {
    if (approve) out.push("RETIRE");
    if (manage) out.push("NEW_VERSION");     // approved definitions are immutable: changes need a new version
  } else if (target.status === "RETIRED") {
    if (manage) out.push("NEW_VERSION");
  }
  return out;
}

// ---------------------------------------------------------------- create / edit form

export interface TargetFormValues {
  name: string;
  description: string;
  source_semantics: string;
  column: string;
  terms: TermInput[];
  feeder_aggregation: string;
  eligible_statuses: string[];
  timezone: string;
  hour_convention: string;          // "" = decide at approval
}
export interface TargetBody {
  name: string;
  description: string;
  source_semantics: string;
  spec: TargetSpec;
  feeder_aggregation: string;
  eligible_statuses: string[];
  timezone: string;
  hour_convention?: string;
}
export type TargetFormErrors = Partial<Record<"name" | "description" | "source_semantics" | "spec" | "feeder_aggregation" | "eligible_statuses" | "timezone" | "hour_convention", string>>;
export type TargetParse = { ok: true; value: TargetBody } | { ok: false; errors: TargetFormErrors };

/** Deliberately blank where the business has not decided (semantics, aggregation, eligible statuses): nothing is pre-selected. */
export const EMPTY_TARGET_FORM: TargetFormValues = {
  name: "", description: "", source_semantics: "", column: "", terms: [], feeder_aggregation: "", eligible_statuses: [],
  timezone: BUSINESS_TZ, hour_convention: "",
};

/**
 * Fill the formula fields with the official demand (DERIVED, the four components with coefficient 1, feeders summed: AGG-1).
 * Name, description, statuses, timezone and hour convention are left as they are; the result is still only a DRAFT.
 */
export function withOfficialDemand(v: TargetFormValues): TargetFormValues {
  return { ...v, source_semantics: "DERIVED", column: "", feeder_aggregation: "SUM",
    terms: OFFICIAL_DEMAND_TERMS.map((column) => ({ column, coefficient: "1" })) };
}

export function isKnownTimezone(tz: string): boolean {
  if (tz.trim() === "") return false;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: tz });
    return true;
  } catch {
    return false;
  }
}

const NAME_RE = /^[A-Za-z0-9._-]+$/;

export function parseTargetForm(v: TargetFormValues): TargetParse {
  const errors: TargetFormErrors = {};
  const name = v.name.trim();
  if (name === "") errors.name = "Required";
  else if (name.length > 100) errors.name = "At most 100 characters";
  else if (!NAME_RE.test(name)) errors.name = "Use letters, digits, dot, dash or underscore only";

  const description = v.description.trim();
  if (description.length < 10) errors.description = description === "" ? "Required" : "Describe the definition in at least 10 characters";
  else if (description.length > 2000) errors.description = "At most 2000 characters";

  if (!(SOURCE_SEMANTICS as readonly string[]).includes(v.source_semantics)) errors.source_semantics = "Required";

  const spec = buildTargetSpec(v.source_semantics, v.column, v.terms);
  if (!spec.ok && !errors.source_semantics) errors.spec = spec.error;

  if (!(FEEDER_AGGREGATIONS as readonly string[]).includes(v.feeder_aggregation)) errors.feeder_aggregation = "Required";

  if (v.eligible_statuses.length === 0) errors.eligible_statuses = "Choose at least one status";
  else if (v.eligible_statuses.some((s) => !(ENTRY_STATUSES as readonly string[]).includes(s))) errors.eligible_statuses = "Unknown status";

  const tz = v.timezone.trim();
  if (!isKnownTimezone(tz)) errors.timezone = "Enter a valid IANA timezone, for example Asia/Dhaka";

  if (v.hour_convention !== "" && !(HOUR_CONVENTIONS as readonly string[]).includes(v.hour_convention)) errors.hour_convention = "Unknown hour convention";

  if (Object.keys(errors).length > 0 || !spec.ok) return { ok: false, errors };
  const body: TargetBody = {
    name, description, source_semantics: v.source_semantics, spec: spec.spec, feeder_aggregation: v.feeder_aggregation,
    eligible_statuses: [...v.eligible_statuses], timezone: tz,
  };
  if (v.hour_convention !== "") body.hour_convention = v.hour_convention;
  return { ok: true, value: body };
}

/**
 * PATCH body for a DRAFT: the backend forbids renaming, so the name is dropped. A blank hour convention is sent as an
 * explicit null (the one field the backend lets a PATCH clear); omitting it would silently keep the old value.
 */
export function toUpdateBody(body: TargetBody): Omit<TargetBody, "name" | "hour_convention"> & { hour_convention: string | null } {
  const { name: _name, hour_convention, ...rest } = body;
  return { ...rest, hour_convention: hour_convention ?? null };
}

/** Form values from an existing definition (for editing a DRAFT, or starting a new version of an approved/retired one). */
export function formFromTarget(t: TargetDefinition): TargetFormValues {
  const spec = t.spec as unknown as TargetSpec | null;
  const isMeasure = (c: unknown): c is MeasureColumn => (MEASURE_COLUMNS as readonly unknown[]).includes(c);
  return {
    name: t.name,
    description: t.description,
    source_semantics: t.source_semantics,
    column: spec?.type === "COLUMN" && isMeasure(spec.column) ? spec.column : "",
    terms: spec?.type === "LINEAR" ? spec.terms.filter((x) => isMeasure(x.column)).map((x) => ({ column: x.column, coefficient: String(x.coefficient) })) : [],
    feeder_aggregation: t.feeder_aggregation,
    eligible_statuses: [...t.eligible_statuses],
    timezone: t.timezone,
    hour_convention: t.hour_convention ?? "",
  };
}

// ---------------------------------------------------------------- approval and retirement

export const APPROVAL_NOTE_MIN = 10;
export const APPROVAL_NOTE_MAX = 1000;
export const RETIRE_REASON_MIN = 5;
export const RETIRE_REASON_MAX = 500;

export interface ApprovalBody { approval_note: string; hour_convention: string }
export type ApprovalParse = { ok: true; value: ApprovalBody } | { ok: false; errors: Partial<Record<"approval_note" | "hour_convention", string>> };

/** The hour convention is chosen explicitly at approval: there is no default. */
export function parseApproval(note: string, hourConvention: string): ApprovalParse {
  const errors: Partial<Record<"approval_note" | "hour_convention", string>> = {};
  const n = note.trim();
  if (n.length < APPROVAL_NOTE_MIN) errors.approval_note = n === "" ? "Required" : `Reference the business sign-off in at least ${APPROVAL_NOTE_MIN} characters`;
  else if (n.length > APPROVAL_NOTE_MAX) errors.approval_note = `At most ${APPROVAL_NOTE_MAX} characters`;
  if (!(HOUR_CONVENTIONS as readonly string[]).includes(hourConvention)) errors.hour_convention = "Choose the hour convention";
  if (Object.keys(errors).length > 0) return { ok: false, errors };
  return { ok: true, value: { approval_note: n, hour_convention: hourConvention } };
}

export function validateRetireReason(text: string): string | null {
  const t = text.trim();
  if (t.length < RETIRE_REASON_MIN) return `Enter a reason of at least ${RETIRE_REASON_MIN} characters`;
  if (text.length > RETIRE_REASON_MAX) return `Must be at most ${RETIRE_REASON_MAX} characters`;
  return null;
}

/** What an entry's hour means under each convention (ml/target.py: HourConvention). Shown beside the approval choice. */
export function hourConventionExample(convention: string): string {
  switch (convention) {
    case "HOUR_BEGINNING": return "Hour 0 is 00:00 to 01:00 and hour 23 is 23:00 to 24:00 of the same date.";
    case "HOUR_ENDING": return "Hour 1 is 00:00 to 01:00 and hour 23 is 22:00 to 23:00; hour 0 is 23:00 to 24:00 of the previous date.";
    default: return "";
  }
}

// ---------------------------------------------------------------- data-quality explorer

export interface QualityForm {
  target_definition_id: string;
  pbs_id: string;
  date_from: string;
  date_to: string;
  hour_convention: string;          // override; only meaningful when the target has no convention yet
  partial_policy: string;           // "drop" | "keep"
}
export interface QualityQuery {
  target_definition_id: number;
  pbs_id: number;
  date_from: string;
  date_to: string;
  partial_policy: "drop" | "keep";
  hour_convention?: string;
}
export type QualityFormErrors = Partial<Record<keyof QualityForm, string>>;
export type QualityParse = { ok: true; value: QualityQuery } | { ok: false; errors: QualityFormErrors };

/**
 * `targetHasConvention`: when the definition already records a convention the server rejects a different override,
 * and the override is not sent at all. When it has none, an override is REQUIRED (the server cannot guess).
 */
export function parseQualityForm(f: QualityForm, targetHasConvention: boolean): QualityParse {
  const errors: QualityFormErrors = {};
  const target = f.target_definition_id.trim();
  const pbs = f.pbs_id.trim();
  if (!/^\d+$/.test(target) || Number(target) < 1) errors.target_definition_id = target === "" ? "Required" : "Choose a value from the list";
  if (!/^\d+$/.test(pbs) || Number(pbs) < 1) errors.pbs_id = pbs === "" ? "Required" : "Choose a value from the list";
  if (!isValidDay(f.date_from)) errors.date_from = f.date_from === "" ? "Required" : "Enter a valid date";
  if (!isValidDay(f.date_to)) errors.date_to = f.date_to === "" ? "Required" : "Enter a valid date";
  if (!errors.date_from && !errors.date_to) {
    const r = checkRange(f.date_from, f.date_to, LIMITS.qualityMaxDays);
    if (!r.ok) errors.date_to = r.error ?? "Invalid range";
  }
  if (f.partial_policy !== "drop" && f.partial_policy !== "keep") errors.partial_policy = "Choose how to treat partially reported hours";
  if (!targetHasConvention) {
    if (!(HOUR_CONVENTIONS as readonly string[]).includes(f.hour_convention)) errors.hour_convention = "This definition has no hour convention yet: choose one to explore";
  }
  if (Object.keys(errors).length > 0) return { ok: false, errors };
  const q: QualityQuery = {
    target_definition_id: Number(target), pbs_id: Number(pbs), date_from: f.date_from, date_to: f.date_to,
    partial_policy: f.partial_policy as "drop" | "keep",
  };
  if (!targetHasConvention) q.hour_convention = f.hour_convention;
  return { ok: true, value: q };
}

export interface QualityPbsView {
  pbsId: number | null;
  slots: string;
  usableHours: string;
  completeness: string;
  statusCounts: { label: string; value: string }[];
  longestGap: string;
  zeroValues: string;
  negativeValues: string;
  flatRuns: string;
  valueRange: string;
  firstTs: string | null;
  lastTs: string | null;
  coverageChanges: string[];
  spanDays: string;
  historyNote: string;
  lessThanOneYear: boolean;
}

const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
const show = (x: unknown): string => { const n = num(x); return n === null ? DASH : String(n); };

/** Defensive: the backend returns free-form dicts, so every field is checked and gaps become dashes, never zeros. */
export function qualityPbsView(raw: Record<string, unknown>): QualityPbsView {
  const counts = (raw["status_counts"] ?? {}) as Record<string, unknown>;
  const history = (raw["history"] ?? {}) as Record<string, unknown>;
  const completeness = num(raw["completeness_pct"]);
  const lo = num(raw["value_min"]);
  const hi = num(raw["value_max"]);
  const mean = num(raw["value_mean"]);
  return {
    pbsId: num(raw["pbs_id"]),
    slots: show(raw["slots"]),
    usableHours: show(raw["usable_hours"]),
    completeness: completeness === null ? DASH : `${completeness.toFixed(1)}%`,
    statusCounts: ["COMPLETE", "PARTIAL", "MISSING", "OVER_REPORTED"].map((k) => ({ label: k, value: show(counts[k]) })),
    longestGap: num(raw["longest_gap_hours"]) === null ? DASH : `${num(raw["longest_gap_hours"])} h`,
    zeroValues: show(raw["zero_values"]),
    negativeValues: show(raw["negative_values"]),
    flatRuns: show(raw["flat_runs_ge_24h"]),
    valueRange: lo === null || hi === null ? DASH : `${lo} to ${hi} MW${mean === null ? "" : ` (mean ${mean})`}`,
    firstTs: typeof raw["first_ts"] === "string" ? raw["first_ts"] : null,
    lastTs: typeof raw["last_ts"] === "string" ? raw["last_ts"] : null,
    coverageChanges: Array.isArray(raw["coverage_change_dates"]) ? raw["coverage_change_dates"].filter((d): d is string => typeof d === "string") : [],
    spanDays: show(history["span_days"]),
    historyNote: typeof history["note"] === "string" ? history["note"] : "",
    lessThanOneYear: history["less_than_one_year"] === true,
  };
}

export interface QualityBanner { tone: "official" | "experimental"; text: string }

export function qualityBanner(r: Pick<DataQualityResponse, "official" | "experimental" | "target" | "hour_convention_used" | "hour_convention_source">): QualityBanner {
  const conv = r.hour_convention_source === "request_override"
    ? `Hour convention ${r.hour_convention_used} was chosen for this exploration only; it is not recorded on the definition.`
    : `Hour convention ${r.hour_convention_used} is recorded on the definition.`;
  if (r.official && !r.experimental) {
    return { tone: "official", text: `Based on the approved definition ${r.target.name} v${r.target.version}. ${conv}` };
  }
  return {
    tone: "experimental",
    text: `EXPERIMENTAL: ${r.target.name} v${r.target.version} is ${r.target.status}, so these figures are not official demand. ${conv}`,
  };
}
