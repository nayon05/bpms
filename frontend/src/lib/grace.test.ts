import assert from "node:assert/strict";
import test from "node:test";
import { LIMITS } from "../contract/generated.ts";
import {
  buildGraceBody, dhakaLocalToIso, effectiveFromProblem, GRACE_DEFAULT, GRACE_MAX, GRACE_MIN, graceFormProblems, graceFormValid, graceProblem,
  graceStateLabel, reasonProblem,
} from "./grace.ts";
import { MAX_LATE_REASON, MIN_LATE_REASON } from "./operationalTime.ts";

const NOW = "2026-12-04T10:00:00+06:00";

test("the bounds come from the contract and are 5, 15 and 60 (U-10)", () => {
  assert.deepEqual([GRACE_MIN, GRACE_DEFAULT, GRACE_MAX], [5, 15, 60]);
  assert.deepEqual([LIMITS.graceMinMinutes, LIMITS.graceDefaultMinutes, LIMITS.graceMaxMinutes], [5, 15, 60]);
});

test("the late-reason limits used by the entry screens are the contract's (no second copy to drift)", () => {
  assert.deepEqual([MIN_LATE_REASON, MAX_LATE_REASON], [LIMITS.lateReasonMinLength, LIMITS.lateReasonMaxLength]);
  assert.deepEqual([MIN_LATE_REASON, MAX_LATE_REASON], [10, 200]);
});

test("grace 5 and 60 are accepted; 4, 61, blanks, decimals, signs and words are not", () => {
  for (const ok of ["5", "15", "60", " 30 ", "060"]) assert.equal(graceProblem(ok), null, ok);
  assert.match(graceProblem("4") ?? "", /at least 5/);
  assert.match(graceProblem("61") ?? "", /at most 60/);
  for (const bad of ["", "   ", "1.5", "-5", "+5", "1e1", "abc", "15 min"]) assert.notEqual(graceProblem(bad), null, bad);
});

test("a Dhaka local time maps to a +06:00 instant; malformed values are refused", () => {
  assert.equal(dhakaLocalToIso("2026-12-10T08:00"), "2026-12-10T08:00:00+06:00");
  assert.equal(Date.parse(dhakaLocalToIso("2026-12-10T08:00") as string), Date.parse("2026-12-10T02:00:00Z"));
  for (const bad of ["", "2026-12-10", "2026-12-10 08:00", "2026-13-10T08:00", "2026-12-10T25:00"]) assert.equal(dhakaLocalToIso(bad), null, bad);
});

test("the effective time must be after the SERVER clock, not the device clock", () => {
  assert.equal(effectiveFromProblem("2026-12-04T10:01", NOW), null);
  assert.match(effectiveFromProblem("2026-12-04T10:00", NOW) ?? "", /future/);       // not even "now"
  assert.match(effectiveFromProblem("2026-12-03T10:00", NOW) ?? "", /future/);
  assert.match(effectiveFromProblem("", NOW) ?? "", /Choose/);
});

test("a reason of 3 to 500 characters is required", () => {
  assert.equal(reasonProblem("ops agreed"), null);
  assert.notEqual(reasonProblem("  ab "), null);
  assert.notEqual(reasonProblem("x".repeat(501)), null);
  assert.equal(reasonProblem("x".repeat(500)), null);
});

test("the request body has exactly the three server fields and trims input", () => {
  const body = buildGraceBody({ minutes: " 30 ", effectiveFrom: "2026-12-10T08:00", reason: "  ops agreed  " }, NOW);
  assert.deepEqual(body, { grace_minutes: 30, effective_from: "2026-12-10T08:00:00+06:00", reason: "ops agreed" });
  assert.deepEqual(Object.keys(body).sort(), ["effective_from", "grace_minutes", "reason"]);   // no pbs_id, no schedule_id
  assert.throws(() => buildGraceBody({ minutes: "61", effectiveFrom: "2026-12-10T08:00", reason: "ops agreed" }, NOW));
});

test("all problems are reported together and the form is valid only when none is left", () => {
  const p = graceFormProblems({ minutes: "4", effectiveFrom: "", reason: "" }, NOW);
  assert.ok(p.minutes && p.effectiveFrom && p.reason);
  assert.equal(graceFormValid(p), false);
  assert.equal(graceFormValid(graceFormProblems({ minutes: "5", effectiveFrom: "2030-01-01T00:00", reason: "ops agreed" }, NOW)), true);
});

test("state labels", () => {
  assert.deepEqual(["CURRENT", "SCHEDULED", "HISTORICAL", "X"].map(graceStateLabel), ["In force", "Scheduled", "Past", "X"]);
});
