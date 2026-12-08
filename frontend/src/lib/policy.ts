// The server's non-secret policy flags (GET /meta), validated and given safe defaults. The server remains the authority:
// these only decide what the UI offers and how it batches requests; every rule is enforced again on the server.
// No React; verified by node:test.
import type { Meta } from "../api/types.ts";
import { BUSINESS_TZ } from "./dates.ts";

/** The backend's default BULK_ENTRY_MAX_ITEMS; used until (or unless) /meta says otherwise. */
export const DEFAULT_BULK_CHUNK = 200;
/** The backend setting is bounded to 1..1000 (config.py). */
const BULK_MAX = 1000;

export interface Policy {
  /** True once a /meta response was received; false means every value below is a default. */
  known: boolean;
  allowDemandEntry: boolean;
  bulkChunk: number;
  requireDistinctTargetApprover: boolean;
  businessTimezone: string;
  reportDefaultStatuses: readonly string[];
}

export const DEFAULT_POLICY: Policy = {
  known: false,
  allowDemandEntry: true,              // unknown: offer it and let the server refuse (it enforces the setting on write)
  bulkChunk: DEFAULT_BULK_CHUNK,
  requireDistinctTargetApprover: false,
  businessTimezone: BUSINESS_TZ,
  reportDefaultStatuses: [],
};

const bool = (v: unknown, fallback: boolean) => (typeof v === "boolean" ? v : fallback);

/** Untrusted JSON in, a complete valid Policy out: a malformed field falls back to its default, never to NaN or 0. */
export function resolvePolicy(meta: Partial<Record<keyof Meta, unknown>> | null | undefined): Policy {
  if (meta === null || meta === undefined || typeof meta !== "object") return DEFAULT_POLICY;
  const chunk = meta.bulk_entry_max_items;
  const tz = meta.business_timezone;
  const statuses = meta.report_default_statuses;
  return {
    known: true,
    allowDemandEntry: bool(meta.allow_demand_entry, DEFAULT_POLICY.allowDemandEntry),
    bulkChunk: typeof chunk === "number" && Number.isInteger(chunk) && chunk >= 1 && chunk <= BULK_MAX ? chunk : DEFAULT_BULK_CHUNK,
    requireDistinctTargetApprover: bool(meta.target_approval_require_distinct_user, false),
    businessTimezone: typeof tz === "string" && tz.trim() !== "" ? tz.trim() : DEFAULT_POLICY.businessTimezone,
    reportDefaultStatuses: Array.isArray(statuses) ? statuses.filter((s): s is string => typeof s === "string") : [],
  };
}

/**
 * Measures the entry grid may offer. When the server forbids demand entry the field is removed (and the page says so):
 * dropping a typed value silently would lose the operator's work.
 */
export function availableMeasures<T extends string>(policy: Policy, all: readonly T[]): T[] {
  return all.filter((f) => f !== "demand_mw" || policy.allowDemandEntry);
}

/** Shown when the server's business timezone differs from the one this app displays and interprets dates in. */
export function timezoneNotice(policy: Policy): string | null {
  if (!policy.known || policy.businessTimezone === BUSINESS_TZ) return null;
  return `The server's business timezone is ${policy.businessTimezone}, but this app shows and interprets dates and hours in `
    + `${BUSINESS_TZ}. Dates and hours may be misaligned until this is resolved; please tell an administrator.`;
}

/** D-03: always in force, for every role. A fixed note for the screens where approving happens (not driven by /meta). */
export const ENTRY_APPROVAL_NOTE =
  "Rule: an entry must be approved by a different person than the one who submitted it. " +
  "A corrected entry must also be approved by someone other than the person who corrected it.";

/** Plain-language notes about approval policy, for the screens where approving happens. */
export function entryApprovalNote(): string {
  return ENTRY_APPROVAL_NOTE;
}

export function targetApprovalNote(policy: Policy): string | null {
  return policy.requireDistinctTargetApprover
    ? "Policy: a target definition must be approved by a different person than the one who created it."
    : null;
}

export const DEMAND_DISABLED_NOTICE =
  "Entering demand is switched off on this server, so the demand measure is not offered. "
  + "Received power, local generation and load-shedding can still be entered.";
