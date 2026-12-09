import assert from "node:assert/strict";
import test from "node:test";
import { LIMITS } from "../contract/generated.ts";
import {
  buildFlatRunBody, canConfigureFlatRun, FLAT_RUN_DEFAULT, FLAT_RUN_MAX, FLAT_RUN_MIN, flatRunFormProblems, flatRunFormValid,
  formatThreshold, thresholdProblem,
} from "./flatRun.ts";
import { makeUser } from "./testing.ts";

const NOW = "2026-12-09T10:00:00+06:00";

test("the bounds come from the contract and are 60, 1440 and 10080 minutes (U-8)", () => {
  assert.deepEqual([FLAT_RUN_MIN, FLAT_RUN_DEFAULT, FLAT_RUN_MAX], [60, 1440, 10080]);
  assert.deepEqual([LIMITS.flatRunMinMinutes, LIMITS.flatRunDefaultMinutes, LIMITS.flatRunMaxMinutes], [60, 1440, 10080]);
});

test("thresholds are read as hours and minutes", () => {
  assert.equal(formatThreshold(1440), "24 h");
  assert.equal(formatThreshold(90), "1 h 30 min");
  assert.equal(formatThreshold(10080), "168 h");
  assert.equal(formatThreshold(45), "45 min");
});

test("only whole minutes inside the bounds are accepted", () => {
  for (const ok of ["60", " 1440 ", "10080"]) assert.equal(thresholdProblem(ok), null, ok);
  assert.match(thresholdProblem("59") ?? "", /at least 60/);
  assert.match(thresholdProblem("10081") ?? "", /at most 10080/);
  for (const bad of ["", "90.5", "-60", "1e3", "abc"]) assert.notEqual(thresholdProblem(bad), null, bad);
});

test("the form needs a valid threshold, a future time (server clock) and a reason; the body has exactly three fields", () => {
  const good = { minutes: "720", effectiveFrom: "2026-12-10T08:00", reason: " ops agreed " };
  assert.ok(flatRunFormValid(flatRunFormProblems(good, NOW)));
  assert.deepEqual(buildFlatRunBody(good, NOW), { threshold_minutes: 720, effective_from: "2026-12-10T08:00:00+06:00", reason: "ops agreed" });
  assert.notEqual(flatRunFormProblems({ ...good, effectiveFrom: "2026-12-09T09:00" }, NOW).effectiveFrom, null);
  assert.notEqual(flatRunFormProblems({ ...good, reason: " a " }, NOW).reason, null);
  assert.throws(() => buildFlatRunBody({ ...good, minutes: "30" }, NOW));
});

test("configuring needs the permission AND the super admin role, like the server", () => {
  assert.equal(canConfigureFlatRun(makeUser("SUPER_ADMIN")), true);
  assert.equal(canConfigureFlatRun(makeUser("PBS_ADMIN")), false);
  assert.equal(canConfigureFlatRun({ ...makeUser("PBS_ADMIN"), permissions: ["anomalies:configure"] }), false);
  assert.equal(canConfigureFlatRun({ ...makeUser("SUPER_ADMIN"), permissions: [] }), false);
  assert.equal(canConfigureFlatRun(null), false);
});
