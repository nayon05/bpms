import assert from "node:assert/strict";
import { test } from "node:test";
import type { PipelineAlert, PipelineStatus } from "../api/types.ts";
import { alertCounts, lastRunView, overallBanner, queueView, severityLabel, severityMark, sortAlerts, STATUS_POLL_MS, workerRows } from "./pipeline.ts";

const DASH = "\u2014";
const AS_OF = "2026-10-27T12:00:00Z";
const alert = (code: string, severity: PipelineAlert["severity"]): PipelineAlert => ({ code, severity, message: code });
const worker = (id: string, ageSec: number, job: number | null = null, types = "TRAIN,FORECAST") =>
  ({ worker_id: id, job_types: types, last_seen_at: new Date(Date.parse(AS_OF) - ageSec * 1000).toISOString(), current_job_id: job });

test("alerts are sorted critical, warning, info and keep the backend order inside a severity", () => {
  const sorted = sortAlerts([alert("a", "info"), alert("b", "warning"), alert("c", "critical"), alert("d", "warning"), alert("e", "critical")]);
  assert.deepEqual(sorted.map((x) => x.code), ["c", "e", "b", "d", "a"]);
  assert.deepEqual(sortAlerts([]), []);
});

test("alert counts and severity wording (never colour alone)", () => {
  assert.deepEqual(alertCounts([alert("a", "critical"), alert("b", "warning"), alert("c", "warning")]), { critical: 1, warning: 2, info: 0 });
  assert.equal(severityLabel("critical"), "Critical");
  assert.equal(severityLabel("warning"), "Warning");
  assert.equal(severityLabel("info"), "Info");
  assert.equal(new Set([severityMark("critical"), severityMark("warning"), severityMark("info")]).size, 3);
});

test("banner: critical outranks warning, and counts are stated", () => {
  const base = { workers: [worker("w", 5)], active_models: 1 };
  assert.deepEqual(overallBanner({ ...base, alerts: [alert("x", "critical"), alert("y", "warning"), alert("z", "warning")] }),
    { tone: "critical", text: "Attention needed: 1 critical alert and 2 warnings." });
  assert.equal(overallBanner({ ...base, alerts: [alert("x", "critical"), alert("y", "critical")] }).text, "Attention needed: 2 critical alerts.");
  assert.deepEqual(overallBanner({ ...base, alerts: [alert("y", "warning")] }), { tone: "warning", text: "1 warning to review." });
});

test("banner: 'ok' only means no critical/warning alert, and it says when nothing is running", () => {
  const ok = overallBanner({ alerts: [], workers: [worker("w", 5)], active_models: 2 });
  assert.deepEqual(ok, { tone: "ok", text: "No critical or warning alerts." });
  assert.ok(!/fine|healthy|all good/i.test(ok.text));
  const idle = overallBanner({ alerts: [alert("NO_ACTIVE_MODEL", "info")], workers: [], active_models: 0 });
  assert.equal(idle.tone, "ok");
  assert.match(idle.text, /No worker has reported yet\./);
  assert.match(idle.text, /No model is active/);
});

test("last run: relative to the server clock, and a missing run is stated rather than dashed", () => {
  const never = lastRunView(null, AS_OF);
  assert.equal(never.text, "No successful run recorded");
  assert.equal(never.absolute, DASH);
  assert.equal(lastRunView("2026-10-27T11:30:00Z", AS_OF).text, "30 min ago");
  assert.equal(lastRunView("2026-10-27T11:59:50Z", AS_OF).text, "just now");
  assert.equal(lastRunView("2026-10-26T09:00:00Z", AS_OF).text, "1 d ago");
  assert.notEqual(lastRunView("2026-10-27T11:30:00Z", AS_OF).absolute, DASH);
});

test("queue: waiting time is measured to as_of; no queue is stated plainly", () => {
  assert.deepEqual(queueView({ queued_ready: 0, oldest_ready_since: null, failed_last_24h: 0 }, AS_OF),
    { ready: "0", oldestWait: "No jobs waiting", failed24h: "0" });
  assert.deepEqual(queueView({ queued_ready: 3, oldest_ready_since: "2026-10-27T11:56:40Z", failed_last_24h: 2 }, AS_OF),
    { ready: "3", oldestWait: "Oldest has waited 3 min 20 s", failed24h: "2" });
  assert.equal(queueView({ queued_ready: 1, oldest_ready_since: "2026-10-27T12:00:30Z", failed_last_24h: 0 }, AS_OF).oldestWait, "Oldest has waited \u2014");
});

test("workers: most recently seen first, job types tidied, idle vs current job, no liveness verdict", () => {
  const rows = workerRows([worker("old", 4000), worker("new", 20, 17), worker("mid", 300, null, "FORECAST")], AS_OF);
  assert.deepEqual(rows.map((r) => r.id), ["new", "mid", "old"]);
  assert.equal(rows[0]?.current, "Job #17");
  assert.equal(rows[1]?.current, "Idle");
  assert.equal(rows[1]?.jobTypes, "FORECAST");
  assert.equal(rows[0]?.jobTypes, "TRAIN, FORECAST");
  assert.equal(rows[0]?.lastSeen, "just now");
  assert.equal(rows[2]?.lastSeen, "1 h ago");
  assert.deepEqual(workerRows([], AS_OF), []);
  assert.equal(workerRows([worker("x", 5, null, " , ")], AS_OF)[0]?.jobTypes, DASH);
  assert.ok(!("alive" in (rows[0] ?? {})));
});

test("the input array is not mutated", () => {
  const input = [worker("a", 900), worker("b", 10)];
  workerRows(input, AS_OF);
  assert.equal(input[0]?.worker_id, "a");
  const alerts = [alert("i", "info"), alert("c", "critical")];
  sortAlerts(alerts);
  assert.equal(alerts[0]?.code, "i");
});

test("status poll period is 15 seconds", () => {
  assert.equal(STATUS_POLL_MS, 15_000);
});

// keep the type import honest
const _typecheck: Pick<PipelineStatus, "queue"> = { queue: { queued_ready: 0, oldest_ready_since: null, failed_last_24h: 0 } };
void _typecheck;
