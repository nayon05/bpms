// Pure helpers for the audit-log screen: filter form -> query, friendly action labels, before/after diff.
// The server stores already-redacted snapshots (secrets appear as "[REDACTED]"); nothing here can reveal more.
// No React; verified by node:test.
import { addDays, isValidDay } from "./dates.ts";

export const REDACTED = "[REDACTED]";
/** Asia/Dhaka has no daylight saving now, so a business day starts at a fixed +06:00 offset. Revisit if that changes. */
const DHAKA_OFFSET = "+06:00";
const TOKEN = /^[A-Za-z0-9_.:-]+$/;        // same character set the server accepts
const MAX: Record<string, number> = { entity_type: 100, entity_id: 100, action_prefix: 100, request_id: 64 };

export interface AuditFilterForm {
  entity_type: string; entity_id: string; actor_user_id: string; action_prefix: string; request_id: string;
  date_from: string; date_to: string;
}
export const EMPTY_AUDIT_FILTERS: AuditFilterForm = {
  entity_type: "", entity_id: "", actor_user_id: "", action_prefix: "", request_id: "", date_from: "", date_to: "",
};
export type AuditFilterErrors = Partial<Record<keyof AuditFilterForm, string>>;
export type AuditQuery = Record<string, string | number>;
export type AuditQueryResult = { ok: true; query: AuditQuery } | { ok: false; errors: AuditFilterErrors };

/** Blank means "no filter". `date_to` is inclusive for the person, exclusive (start of the next day) for the server. */
export function buildAuditQuery(f: AuditFilterForm): AuditQueryResult {
  const errors: AuditFilterErrors = {};
  const query: AuditQuery = {};
  for (const key of ["entity_type", "entity_id", "action_prefix", "request_id"] as const) {
    const v = f[key].trim();
    if (v === "") continue;
    if (v.length > (MAX[key] ?? 100)) errors[key] = `At most ${MAX[key]} characters`;
    else if (!TOKEN.test(v)) errors[key] = "Use letters, digits and _ . : - only";
    else query[key] = v;
  }
  const actor = f.actor_user_id.trim();
  if (actor !== "") {
    if (/^\d+$/.test(actor) && Number(actor) >= 1) query["actor_user_id"] = Number(actor);
    else errors.actor_user_id = "Enter a positive number";
  }
  const from = f.date_from.trim();
  const to = f.date_to.trim();
  if (from !== "" && !isValidDay(from)) errors.date_from = "Enter a valid date";
  if (to !== "" && !isValidDay(to)) errors.date_to = "Enter a valid date";
  if (!errors.date_from && !errors.date_to) {
    if (from !== "" && to !== "" && from > to) errors.date_to = "The end date must not be before the start date";
    else {
      if (from !== "") query["occurred_from"] = `${from}T00:00:00${DHAKA_OFFSET}`;
      if (to !== "") query["occurred_to"] = `${addDays(to, 1)}T00:00:00${DHAKA_OFFSET}`;
    }
  }
  return Object.keys(errors).length > 0 ? { ok: false, errors } : { ok: true, query };
}

const LABELS: Record<string, string> = {
  "user.create": "User created",
  "user.update": "User updated",
  "user.activate": "User reactivated",
  "user.deactivate": "User deactivated",
  "user.reset_password": "Password reset by an administrator",
  "auth.change_password": "Password changed by the user",
  "auth.change_password_failed": "Password change refused (wrong current password)",
};

/** A friendly label for known actions; anything else is shown exactly as recorded so nothing is hidden or renamed. */
export function auditActionLabel(action: string): string {
  return LABELS[action] ?? action;
}

export interface DiffRow { field: string; before: string; after: string; redacted: boolean }

export function formatAuditValue(v: unknown): string {
  if (v === undefined) return "\u2014";
  if (v === null) return "null";
  if (typeof v === "string") return v;
  return JSON.stringify(v);
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Fields that differ between the two snapshots (one side may be absent: a creation or a removal). Sorted by name. */
export function diffAudit(oldValues: Record<string, unknown> | null, newValues: Record<string, unknown> | null): DiffRow[] {
  const o = oldValues ?? {};
  const n = newValues ?? {};
  const keys = [...new Set([...Object.keys(o), ...Object.keys(n)])].sort();
  const rows: DiffRow[] = [];
  for (const k of keys) {
    if (k in o && k in n && same(o[k], n[k])) continue;
    rows.push({
      field: k, before: formatAuditValue(o[k]), after: formatAuditValue(n[k]),
      redacted: o[k] === REDACTED || n[k] === REDACTED,
    });
  }
  return rows;
}
