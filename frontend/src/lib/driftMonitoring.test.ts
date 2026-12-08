import assert from "node:assert/strict";
import { test } from "node:test";
import type { DriftMonitoring } from "../api/types.ts";
import { driftCardView, driftStatusLabel, rowView } from "./driftMonitoring.ts";

const AS_OF = "2026-11-25T12:00:00Z";
const finding = (code: string, severity: string, id = 7) => ({ code, severity, model_version_id: id, message: `${code} message`, observed: 1, expected: 0.5, n: 200 });
const row = (id: number, status: string, findings: unknown[] = [], over: Record<string, unknown> = {}) =>
  ({ model_version_id: id, pbs_id: 3, result_status: status, n_forecasts: 336, n_matched: 336, findings, error: null, ...over });
const mon = (over: Record<string, unknown> = {}): DriftMonitoring => ({
  state: "OK", interval_hours: 24, stale_after_hours: 48, last_success_at: "2026-11-25T03:00:00Z", last_attempt_at: "2026-11-25T03:00:00Z",
  last_job_status: "SUCCEEDED", last_job_error: null, check_date: "2026-11-25", window: { start: "2026-11-12", end: "2026-11-25" },
  advisory_note: "Advisory.", models_checked: 0, counts: {}, models_shown: 0, models: [], models_with_warnings: 0, ...over,
} as unknown as DriftMonitoring);

test("a server without the section, or with garbage, is 'unavailable' and never claims anything about drift", () => {
  for (const bad of [undefined, null, {}, { state: 5 }, "x", []] as unknown[]) {
    const v = driftCardView(bad as DriftMonitoring, AS_OF);
    assert.equal(v.state, "unavailable"); assert.equal(v.tone, "info"); assert.equal(v.rows.length, 0);
  }
  assert.equal(driftCardView(mon({ state: "SOMETHING_NEW" }), AS_OF).state, "unavailable");
});

test("never run: says nothing was checked and that the absence of warnings means nothing", () => {
  const v = driftCardView(mon({ state: "NEVER_RUN", last_success_at: null, check_date: null, window: null }), AS_OF);
  assert.equal(v.state, "never_run"); assert.match(v.text, /no model has been checked/); assert.equal(v.lastSuccessAbsolute, "\u2014");
  assert.equal(v.summary, null); assert.equal(v.checkLine, null);
});

test("failed and stale are warnings about the monitoring itself and include the reason or the age limit", () => {
  const f = driftCardView(mon({ state: "FAILED", last_job_error: "RuntimeError: x" }), AS_OF);
  assert.equal(f.state, "failed"); assert.equal(f.tone, "warning"); assert.match(f.text, /RuntimeError: x/); assert.match(f.text, /not being monitored/);
  const s = driftCardView(mon({ state: "STALE", stale_after_hours: 48 }), AS_OF);
  assert.equal(s.state, "stale"); assert.equal(s.tone, "warning"); assert.match(s.text, /48 hours/);
});

test("ok with no findings is a quiet note that does not equate 'not assessed' with healthy", () => {
  const v = driftCardView(mon({ models_checked: 3, models: [row(1, "NO_DRIFT"), row(2, "INSUFFICIENT_LIVE_DATA", [finding("INSUFFICIENT_LIVE_DATA", "info", 2)]),
    row(3, "NO_TRAINING_BASELINE")] }), AS_OF);
  assert.equal(v.state, "ok"); assert.equal(v.tone, "info"); assert.equal(v.warningRows.length, 0);
  assert.equal(v.summary, "3 models checked: 0 with advisory warnings, 1 with no drift detected, 2 not assessed.");
  assert.match(v.text, /not assessed/);
});

test("only a finding with severity exactly 'warning' raises an advisory warning", () => {
  const v = driftCardView(mon({ models_checked: 5, models: [
    row(1, "DRIFT_DETECTED", [finding("BIAS_SHIFT", "warning", 1)]),
    row(2, "DRIFT_DETECTED", [finding("BIAS_SHIFT", "critical", 2)]),              // unknown severity: quiet
    row(3, "DRIFT_DETECTED", [finding("BIAS_SHIFT", "WARNING", 3)]),               // wrong case: quiet
    row(4, "DRIFT_DETECTED", []),                                                  // status alone never alarms
    row(5, "NO_DRIFT", [finding("X", "warning", 5)]),                              // the finding decides, not the status
  ] }), AS_OF);
  assert.deepEqual(v.warningRows.map((r) => r.key), ["1", "5"]);
  assert.equal(v.tone, "warning"); assert.match(v.text, /^2 models show advisory drift warnings/);
  assert.equal(v.rows.find((r) => r.key === "2")?.warnings.length, 0); assert.equal(v.rows.find((r) => r.key === "2")?.notes.length, 1);
});

test("malformed rows and findings are dropped or neutralised, never trusted", () => {
  for (const bad of [null, 5, "x", [], {}, { model_version_id: "7", result_status: "NO_DRIFT" }, { model_version_id: 7 }, { model_version_id: NaN, result_status: "A" }]) {
    assert.equal(rowView(bad), null);
  }
  const r = rowView({ model_version_id: 7, result_status: "WHATEVER", findings: ["junk", null, { code: 1 }, { code: "A", severity: 5, message: 9 }], n_matched: "x" })!;
  assert.equal(r.label, "Unrecognised result"); assert.equal(r.assessed, false); assert.equal(r.warnings.length, 0);
  assert.equal(r.notes.length, 1); assert.equal(r.notes[0]!.severity, "info"); assert.equal(r.notes[0]!.message, ""); assert.equal(r.scored, "\u2014");
  const v = driftCardView(mon({ models: "nope" as unknown as [] }), AS_OF);
  assert.equal(v.rows.length, 0); assert.equal(v.state, "ok");
});

test("truncation is stated, labels are plain and quiet, and the advisory statement is always present", () => {
  const rows = Array.from({ length: 3 }, (_, i) => row(i + 1, "NO_DRIFT"));
  const v = driftCardView(mon({ models_checked: 80, models: rows }), AS_OF);
  assert.equal(v.truncated, "Showing 3 of 80 models, advisory warnings first.");
  assert.match(driftCardView(mon({ advisory_note: "" }), AS_OF).advisory, /never change a model's status/);
  for (const s of ["DRIFT_DETECTED", "NO_DRIFT", "INSUFFICIENT_LIVE_DATA", "NO_SCORED_FORECASTS", "NO_TRAINING_BASELINE", "NO_TRAINING_RANGE", "CHECK_FAILED"]) {
    assert.notEqual(driftStatusLabel(s), "Unrecognised result");
  }
  assert.doesNotMatch(driftStatusLabel("DRIFT_DETECTED") + driftStatusLabel("CHECK_FAILED"), /error|critical|alarm/i);
});

test("a check that wrote failure records is flagged without alarm wording", () => {
  const v = driftCardView(mon({ models_checked: 1, models: [row(1, "CHECK_FAILED", [], { error: "RuntimeError: boom", n_matched: 0, n_forecasts: 0 })] }), AS_OF);
  assert.equal(v.tone, "warning"); assert.equal(v.rows[0]!.error, "RuntimeError: boom"); assert.equal(v.rows[0]!.assessed, false);
});
