// Top-bar notifications. There is no notification table or API on the server: every notification here is built
// from live, permission-scoped data the server already returns (entries waiting for review, open data flags,
// pipeline alerts), so nothing is invented. Read/unread is remembered in this browser only, per account.
// No React; verified by node:test.
import { addDays } from "./dates.ts";
import { can, hasDataScope, mustChangePassword, PERM, type CurrentUser } from "./permissions.ts";

export type NotificationSeverity = "info" | "warning" | "critical";

export interface AppNotification {
  /** Stable per kind of notification (one per source, one per pipeline alert code). */
  id: string;
  title: string;
  message: string;
  /** In-app path: always a page in NAV_ITEMS that the same permission opens. */
  href: string;
  /** When the underlying fact happened or was last checked by the server; null when unknown. */
  at: string | null;
  severity: NotificationSeverity;
  /** Changes when the content changes, so a changed notification is unread again. */
  signature: string;
}

/** Which sources this account may see. The server enforces the same permissions; this only avoids useless calls. */
export interface NotificationSources { reviewQueue: boolean; openFlags: boolean; pipeline: boolean }

export function notificationSources(user: CurrentUser | null | undefined): NotificationSources {
  if (!user || mustChangePassword(user) || !hasDataScope(user)) return { reviewQueue: false, openFlags: false, pipeline: false };
  return {
    reviewQueue: can(user, PERM.ENTRIES_APPROVE) && can(user, PERM.ENTRIES_READ),
    openFlags: can(user, PERM.ANOMALIES_REVIEW) && can(user, PERM.REPORTS_READ),
    pipeline: can(user, PERM.FORECAST_TRAIN),
  };
}

/** The Entry review page opens on the last 7 days (today - 6 .. today); the count covers the same window. */
export const REVIEW_WINDOW_DAYS = 7;
export function reviewWindow(today: string): { from: string; to: string } {
  return { from: addDays(today, -(REVIEW_WINDOW_DAYS - 1)), to: today };
}
export const REVIEW_HREF = "/entries/review?status=SUBMITTED";
/** The Data flags page opens on OPEN flags by default. */
export const FLAGS_HREF = "/anomalies";
export const PIPELINE_HREF = "/forecasting/status";

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

export function reviewNotification(total: number, checkedAt: string | null): AppNotification | null {
  if (!(total > 0)) return null;
  return {
    id: "entries.submitted",
    title: "Entries awaiting review",
    message: `${total} submitted ${plural(total, "entry", "entries")} from the last ${REVIEW_WINDOW_DAYS} days ${plural(total, "is", "are")} waiting for approval.`,
    href: REVIEW_HREF,
    at: checkedAt,
    severity: "info",
    signature: String(total),
  };
}

/** `newest` is the first flag of GET /anomalies?status=OPEN (newest first). */
export function openFlagsNotification(total: number, newest: { id: number; created_at: string } | undefined): AppNotification | null {
  if (!(total > 0)) return null;
  return {
    id: "anomalies.open",
    title: "Open data flags",
    message: `${total} data ${plural(total, "flag needs", "flags need")} a review decision.`,
    href: FLAGS_HREF,
    at: newest?.created_at ?? null,
    severity: "warning",
    signature: `${total}:${newest?.id ?? ""}`,
  };
}

export function pipelineNotifications(status: { as_of: string; alerts: readonly { code: string; severity: string; message: string }[] }): AppNotification[] {
  return status.alerts.map((a) => {
    const severity: NotificationSeverity = a.severity === "critical" ? "critical" : a.severity === "warning" ? "warning" : "info";
    return {
      id: `pipeline.${a.code}`,
      title: severity === "critical" ? "Forecast pipeline problem" : "Forecast pipeline notice",
      message: a.message,
      href: PIPELINE_HREF,
      at: status.as_of,
      severity,
      signature: `${a.severity}:${a.message}`,
    };
  });
}

const RANK: Record<NotificationSeverity, number> = { critical: 0, warning: 1, info: 2 };
/** Most severe first, then newest first; stable otherwise. */
export function sortNotifications(items: readonly AppNotification[]): AppNotification[] {
  const t = (n: AppNotification) => (n.at ? new Date(n.at).getTime() || 0 : 0);
  return [...items].sort((a, b) => RANK[a.severity] - RANK[b.severity] || t(b) - t(a));
}

/** id -> signature that was read. */
export type ReadState = Record<string, string>;

export function readStateKey(userId: number): string {
  return `bpms.notifications.read.${userId}`;
}

/** Anything malformed in storage counts as "nothing read" (never trusted, never thrown). */
export function parseReadState(raw: string | null): ReadState {
  if (!raw) return {};
  try {
    const v: unknown = JSON.parse(raw);
    if (!v || typeof v !== "object" || Array.isArray(v)) return {};
    return Object.fromEntries(Object.entries(v).filter((e): e is [string, string] => typeof e[1] === "string"));
  } catch {
    return {};
  }
}

export function isUnread(n: AppNotification, read: ReadState): boolean {
  return read[n.id] !== n.signature;
}

export function unreadCount(items: readonly AppNotification[], read: ReadState): number {
  return items.filter((n) => isUnread(n, read)).length;
}

/** Marks the given notifications read; entries for notifications that no longer exist are dropped. */
export function markRead(read: ReadState, marked: readonly AppNotification[], current: readonly AppNotification[]): ReadState {
  const live = new Set(current.map((n) => n.id));
  const next: ReadState = Object.fromEntries(Object.entries(read).filter(([id]) => live.has(id)));
  for (const n of marked) next[n.id] = n.signature;
  return next;
}

/** Badge text: a count up to 9, then "9+". */
export function badgeText(count: number): string {
  return count > 9 ? "9+" : String(count);
}
