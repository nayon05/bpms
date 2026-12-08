import assert from "node:assert/strict";
import { test } from "node:test";
import { driftLine, driftTitle, splitDrift } from "./drift.ts";

const f = (code: string, severity: string, id = 7, message = "m") => ({ code, severity, model_version_id: id, message });

test("only warnings can raise an alert; every other severity, known or not, is a quiet note", () => {
  const all = [f("A", "warning"), f("B", "info"), f("C", "critical"), f("D", ""), f("E", "WARNING"), f("F", "warning")];
  const { warnings, notes } = splitDrift(all);
  assert.deepEqual(warnings.map((x) => x.code), ["A", "F"]);
  assert.deepEqual(notes.map((x) => x.code), ["B", "C", "D", "E"]);                  // "critical" and "WARNING" never escalate
});

test("order is preserved within each group and nothing is lost or duplicated", () => {
  const all = [f("A", "info"), f("B", "warning"), f("C", "info"), f("D", "warning")];
  const { warnings, notes } = splitDrift(all);
  assert.deepEqual(warnings.map((x) => x.code), ["B", "D"]);
  assert.deepEqual(notes.map((x) => x.code), ["A", "C"]);
  assert.equal(warnings.length + notes.length, all.length);
});

test("a missing, null or empty list is simply no findings", () => {
  for (const none of [undefined, null, []]) assert.deepEqual(splitDrift(none), { warnings: [], notes: [] });
});

test("known codes have a plain title and an unknown code falls back instead of showing a raw identifier", () => {
  assert.equal(driftTitle("WAPE_ABOVE_TRAINING_RANGE"), "Error above the training range");
  assert.equal(driftTitle("BIAS_SHIFT"), "Bias has shifted");
  assert.equal(driftTitle("INTERVAL_COVERAGE_LOW"), "Interval coverage is low");
  assert.equal(driftTitle("INSUFFICIENT_LIVE_DATA"), "Not enough live data");
  assert.equal(driftTitle("NO_TRAINING_RANGE"), "No training range to compare with");
  assert.equal(driftTitle("NO_TRAINING_BASELINE"), "No training evaluation stored");
  assert.equal(driftTitle("SOMETHING_NEW"), "Observation");
  assert.equal(driftTitle(""), "Observation");
});

test("a line names the model and carries the server's message unchanged", () => {
  assert.equal(driftLine({ model_version_id: 12, message: "Live WAPE 8.0% is above." }), "Model #12: Live WAPE 8.0% is above.");
});
