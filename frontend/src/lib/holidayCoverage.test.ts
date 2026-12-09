import assert from "node:assert/strict";
import test from "node:test";
import { canManageHolidayCoverage, canSeeHolidayCoverage, coverageBody, coverageLabel, coverageProblems, coverageValid } from "./holidayCoverage.ts";
import { makeUser } from "./testing.ts";

const cur = { id: 1, version_no: 1, covered_from: "2025-01-01", covered_to: "2026-12-31", effective_from: "2026-12-09T04:00:00Z",
  reason: "gazette", created_by: 1, current: true };
const F = { from: "2025-01-01", to: "2027-12-31", withdraw: false, reason: "2027 gazette entered" };

test("who sees and who changes the coverage", () => {
  assert.equal(canSeeHolidayCoverage(makeUser("SUPER_ADMIN", null)), true);
  assert.equal(canManageHolidayCoverage(makeUser("SUPER_ADMIN", null)), true);
  assert.equal(canSeeHolidayCoverage(makeUser("PBS_ADMIN")), false);
  assert.equal(canManageHolidayCoverage({ ...makeUser("PBS_ADMIN"), permissions: ["schedules:manage", "schedules:read"] }), false);
  assert.equal(canManageHolidayCoverage(null), false);
});

test("labels", () => {
  assert.equal(coverageLabel(cur), "2025-01-01 to 2026-12-31");
  assert.equal(coverageLabel(null), "Nothing declared");
  assert.equal(coverageLabel({ covered_from: null, covered_to: null }), "Nothing declared");
});

test("form problems mirror the server", () => {
  assert.equal(coverageValid(coverageProblems(F, cur)), true);
  assert.match(coverageProblems({ ...F, from: "" }, cur).from ?? "", /first covered date/);
  assert.match(coverageProblems({ ...F, to: "2024-01-01" }, cur).to ?? "", /must not be before/);
  assert.match(coverageProblems({ ...F, reason: " a " }, cur).reason ?? "", /at least 3/);
  assert.match(coverageProblems({ ...F, reason: "x".repeat(501) }, cur).reason ?? "", /at most 500/);
  assert.match(coverageProblems({ ...F, to: "2026-12-31" }, cur).from ?? "", /already the declared/);
  assert.match(coverageProblems({ ...F, withdraw: true }, null).from ?? "", /nothing to withdraw/);
  assert.equal(coverageValid(coverageProblems({ ...F, from: "", to: "", withdraw: true }, cur)), true);
});

test("the body sends both dates or neither", () => {
  assert.deepEqual(coverageBody(F), { covered_from: "2025-01-01", covered_to: "2027-12-31", reason: "2027 gazette entered" });
  assert.deepEqual(coverageBody({ ...F, withdraw: true }), { covered_from: null, covered_to: null, reason: "2027 gazette entered" });
});
