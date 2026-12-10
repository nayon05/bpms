// Pure logic for the entry review screen: building workflow requests, planning bulk actions, revision timelines.
// UI hints only: the server enforces transitions, permissions, reasons and optimistic locking.
import { WORKFLOW_TRANSITIONS } from "../contract/generated.ts";
import type { EntryLike } from "./entryGrid.ts";
import {
  type DemandSource, MEASURE_FIELDS, sameMw, validateMw, type MeasureField, WRITABLE_FIELDS, type WritableField,
} from "./entryValidation.ts";
import { actionsFor, type ActionHint, type EntryAction } from "./workflow.ts";
import type { CurrentUser } from "./permissions.ts";

export const MIN_REASON_LENGTH = 3;

export interface TransitionInput {
  reason: string;
  /** Current text of the value inputs (pre-filled from the entry). Only used by CORRECT. Demand is never among them (DEM-1). */
  values: Record<WritableField, string>;
}
export interface TransitionBody {
  action: EntryAction;
  version: number;
  reason?: string;
  values?: Partial<Record<WritableField, string | null>>;
}
export type TransitionErrors = Partial<Record<WritableField | "reason" | "values", string>>;
export type TransitionBuild = { ok: true; body: TransitionBody } | { ok: false; errors: TransitionErrors };

export function currentValues(entry: EntryLike): Record<WritableField, string> {
  return {
    received_from_grid_mw: entry.received_from_grid_mw ?? "", local_generation_mw: entry.local_generation_mw ?? "",
    loadshed_mw: entry.loadshed_mw ?? "", loss_mw: entry.loss_mw ?? "",
  };
}

export function buildTransition(hint: Pick<ActionHint, "action" | "reasonRequired" | "editsValues">, entry: EntryLike, input: TransitionInput): TransitionBuild {
  const errors: TransitionErrors = {};
  const reason = input.reason.trim();
  if (hint.reasonRequired && reason.length < MIN_REASON_LENGTH) errors.reason = `Give a reason (at least ${MIN_REASON_LENGTH} characters). It is kept in the audit trail.`;

  let values: Partial<Record<WritableField, string | null>> | undefined;
  if (hint.editsValues) {
    values = {};
    const before = currentValues(entry);
    for (const f of WRITABLE_FIELDS) {
      if (sameMw(input.values[f], before[f])) continue;
      const r = validateMw(input.values[f]);
      if (!r.ok) errors[f] = r.error; else values[f] = r.value;
    }
    if (Object.keys(values).length === 0 && !WRITABLE_FIELDS.some((f) => errors[f])) errors.values = "Change at least one value for a correction.";
  }
  if (Object.keys(errors).length > 0) return { ok: false, errors };
  const body: TransitionBody = { action: hint.action, version: entry.version };
  if (reason) body.reason = reason;
  if (values) body.values = values;
  return { ok: true, body };
}

// ---- bulk actions -----------------------------------------------------------------------------------------
export interface BulkPlan<T extends EntryLike = EntryLike> {
  runnable: T[];
  skipped: { entry: T; why: string }[];
}

/** Bulk only supports actions that need neither a reason nor new values (e.g. SUBMIT, APPROVE, LOCK). */
export function planBulk<T extends EntryLike>(entries: readonly T[], action: EntryAction): BulkPlan<T> {
  const plan: BulkPlan<T> = { runnable: [], skipped: [] };
  for (const entry of entries) {
    const t = WORKFLOW_TRANSITIONS.find((x) => x.action === action && x.from === entry.status);
    if (!t) plan.skipped.push({ entry, why: `Cannot ${action.toLowerCase()} an entry that is ${entry.status.toLowerCase()}` });
    else if (t.reasonRequired || t.editsValues) plan.skipped.push({ entry, why: "This action needs a reason or new values: use the row action" });
    else plan.runnable.push(entry);
  }
  return plan;
}

export interface BulkOption { action: EntryAction; runnable: number; of: number }

/** Simple (bulk-capable) actions the user may attempt on at least one selected entry. */
export function bulkOptions(entries: readonly EntryLike[], user: CurrentUser | null | undefined): BulkOption[] {
  const counts = new Map<EntryAction, number>();
  for (const e of entries) {
    for (const hint of actionsFor(e.status, user)) {
      if (hint.reasonRequired || hint.editsValues) continue;
      counts.set(hint.action, (counts.get(hint.action) ?? 0) + 1);
    }
  }
  return [...counts.entries()].map(([action, runnable]) => ({ action, runnable, of: entries.length }));
}

// ---- error wording --------------------------------------------------------------------------------------------
export function transitionErrorHint(e: { status: number; message: string }): string {
  if (e.status === 409 && /modified by someone else/i.test(e.message)) return "Someone else changed this entry. The list has been refreshed; review it and try again.";
  if (e.status === 409) return e.message;
  if (e.status === 403) return `${e.message}. This can also mean the approver must be a different person from the submitter.`;
  if (e.status === 404) return "This entry is not available to you any more.";
  return e.message;
}

// ---- revision timeline ------------------------------------------------------------------------------------------
export interface RevisionLike {
  revision_no: number;
  received_from_grid_mw: string | null; local_generation_mw: string | null; loadshed_mw: string | null; demand_mw: string | null; loss_mw: string | null;
  status: string; changed_by: number | null; change_reason: string | null; recorded_at: string;
  server_received_at?: string | null; is_late_write?: boolean;
  /** DEM-1: origin of this revision's demand (absent in old responses). */
  demand_source?: DemandSource;
}
export interface TimelineItem {
  revisionNo: number;
  recordedAt: string;
  changedBy: number | null;
  reason: string | null;
  statusFrom: string | null;
  statusTo: string;
  /** For demand, the origin of each side (DEM-1: entered history or calculated by the server); undefined when unknown. */
  changes: { field: MeasureField; from: string | null; to: string | null; fromSource?: DemandSource; toSource?: DemandSource }[];
  isFirst: boolean;
  /** This write was entered after the entry window closed (its reason is the revision reason). */
  lateWrite: boolean;
  receivedAt: string | null;
}

export function buildTimeline(revisions: readonly RevisionLike[]): TimelineItem[] {
  const sorted = [...revisions].sort((a, b) => a.revision_no - b.revision_no);
  return sorted.map((rev, i) => {
    const prev = sorted[i - 1] ?? null;
    const changes: TimelineItem["changes"] = [];
    for (const f of MEASURE_FIELDS) {
      const from = prev ? prev[f] : null;
      const to = rev[f];
      const same = from === null || to === null ? from === to : sameMw(from, to);
      if (!same) {
        changes.push(f === "demand_mw" ? { field: f, from, to, fromSource: prev?.demand_source, toSource: rev.demand_source } : { field: f, from, to });
      }
    }
    return {
      revisionNo: rev.revision_no, recordedAt: rev.recorded_at, changedBy: rev.changed_by, reason: rev.change_reason,
      statusFrom: prev ? prev.status : null, statusTo: rev.status, changes, isFirst: prev === null,
      lateWrite: rev.is_late_write === true, receivedAt: rev.server_received_at ?? null,
    };
  });
}
