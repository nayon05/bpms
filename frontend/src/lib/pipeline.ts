// Pure view-model helpers for the Pipeline status screen. The backend decides what is an alert (app/ml/health.py);
// nothing here invents a threshold or a verdict. Ages are measured against the SERVER's `as_of`, not the browser
// clock, so a skewed client clock cannot make a healthy pipeline look stale. No React; verified by node:test.
import type { PipelineAlert, PipelineStatus } from "../api/types.ts";
import { formatDateTime, relativeAge } from "./format.ts";
import { formatDuration } from "./training.ts";

const DASH = "\u2014";

/** Refresh period of the status screen. */
export const STATUS_POLL_MS = 15_000;

export type Severity = PipelineAlert["severity"];
const ORDER: Record<Severity, number> = { critical: 0, warning: 1, info: 2 };

/** Critical first, then warning, then info; the backend's order is kept within a severity. */
export function sortAlerts(alerts: readonly PipelineAlert[]): PipelineAlert[] {
  return alerts
    .map((a, i) => ({ a, i }))
    .sort((x, y) => (ORDER[x.a.severity] ?? 3) - (ORDER[y.a.severity] ?? 3) || x.i - y.i)
    .map((x) => x.a);
}

export function severityLabel(s: Severity): string {
  return s === "critical" ? "Critical" : s === "warning" ? "Warning" : "Info";
}

/** Decorative mark; the severity is always also conveyed in words (never colour alone). */
export function severityMark(s: Severity): string {
  return s === "critical" ? "\u2716" : s === "warning" ? "\u26A0" : "\u2139";
}

export function alertCounts(alerts: readonly PipelineAlert[]): Record<Severity, number> {
  const c: Record<Severity, number> = { critical: 0, warning: 0, info: 0 };
  for (const a of alerts) if (a.severity in c) c[a.severity] += 1;
  return c;
}

export interface StatusBanner { tone: "critical" | "warning" | "ok"; text: string }

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/**
 * Overall banner derived from the alerts. "ok" means only that the backend raised no critical or warning alert; it
 * is deliberately not worded as "everything is fine", and states plainly when nothing is actually running.
 */
export function overallBanner(status: Pick<PipelineStatus, "alerts" | "workers" | "active_models">): StatusBanner {
  const c = alertCounts(status.alerts);
  if (c.critical > 0) {
    const extra = c.warning > 0 ? ` and ${plural(c.warning, "warning")}` : "";
    return { tone: "critical", text: `Attention needed: ${plural(c.critical, "critical alert")}${extra}.` };
  }
  if (c.warning > 0) return { tone: "warning", text: `${plural(c.warning, "warning")} to review.` };
  const notes: string[] = [];
  if (status.workers.length === 0) notes.push("No worker has reported yet.");
  if (status.active_models === 0) notes.push("No model is active, so no scheduled forecasts are produced.");
  return { tone: "ok", text: ["No critical or warning alerts.", ...notes].join(" ") };
}

export interface LastRunView { text: string; absolute: string }

export function lastRunView(iso: string | null | undefined, asOf: string): LastRunView {
  if (!iso) return { text: "No successful run recorded", absolute: DASH };
  return { text: relativeAge(iso, new Date(asOf)), absolute: formatDateTime(iso) };
}

export interface QueueView { ready: string; oldestWait: string; failed24h: string }

export function queueView(queue: PipelineStatus["queue"], asOf: string): QueueView {
  let oldestWait = "No jobs waiting";
  if (queue.oldest_ready_since) {
    const ms = new Date(asOf).getTime() - new Date(queue.oldest_ready_since).getTime();
    oldestWait = `Oldest has waited ${formatDuration(ms)}`;
  }
  return { ready: String(queue.queued_ready), oldestWait, failed24h: String(queue.failed_last_24h) };
}

export interface WorkerRowView {
  id: string;
  jobTypes: string;
  lastSeen: string;
  lastSeenAbsolute: string;
  current: string;
}

/** Most recently seen first. No "alive/dead" verdict: the backend's liveness threshold is not part of the response. */
export function workerRows(workers: PipelineStatus["workers"], asOf: string): WorkerRowView[] {
  const now = new Date(asOf);
  return [...workers]
    .sort((a, b) => new Date(b.last_seen_at).getTime() - new Date(a.last_seen_at).getTime())
    .map((w) => ({
      id: w.worker_id,
      jobTypes: w.job_types.split(",").map((t) => t.trim()).filter(Boolean).join(", ") || DASH,
      lastSeen: relativeAge(w.last_seen_at, now),
      lastSeenAbsolute: formatDateTime(w.last_seen_at),
      current: w.current_job_id === null ? "Idle" : `Job #${w.current_job_id}`,
    }));
}
