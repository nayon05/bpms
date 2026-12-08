import assert from "node:assert/strict";
import { test } from "node:test";
import { previewReassignment, rangesOverlap, type AssignmentLike } from "./assignments.ts";

// These cases are ported from backend/tests/unit/test_reassignment_planning.py so the two stay in agreement.
const A = (id: number, pbs_id: number, effective_from: string, effective_to: string | null = null): AssignmentLike => ({ id, pbs_id, effective_from, effective_to });
const bad = (r: ReturnType<typeof previewReassignment>) => { assert.ok(!r.ok); return r.error; };

test("an open-ended assignment ends the day before the new one starts", () => {
  const r = previewReassignment([A(1, 10, "2026-01-01")], 20, "2026-04-01", null);
  assert.deepEqual(r, { ok: true, truncate: { id: 1, newEnd: "2026-03-31" }, created: { from: "2026-04-01", to: null } });
});

test("a finite current assignment is truncated; month and year boundaries are handled", () => {
  const r = previewReassignment([A(1, 10, "2026-01-01", "2026-12-31")], 20, "2026-06-15", null);
  assert.ok(r.ok && r.truncate?.newEnd === "2026-06-14");
  const first = previewReassignment([A(1, 10, "2025-12-01")], 20, "2026-01-01", null);
  assert.ok(first.ok && first.truncate?.newEnd === "2025-12-31");
});

test("same PBS or same start date is rejected", () => {
  assert.match(bad(previewReassignment([A(1, 10, "2026-01-01")], 10, "2026-04-01", null)), /already assigned to this PBS/);
  assert.match(bad(previewReassignment([A(1, 10, "2026-04-01")], 20, "2026-04-01", null)), /starts on or after/);
});

test("a gap means nothing to truncate", () => {
  const r = previewReassignment([A(1, 10, "2026-01-01", "2026-02-28")], 20, "2026-04-01", null);
  assert.ok(r.ok && r.truncate === null);
});

test("a later assignment blocks an open-ended period but not a bounded one", () => {
  const later = A(2, 30, "2026-09-01");
  const current = A(1, 10, "2026-01-01", "2026-08-31");
  assert.match(bad(previewReassignment([current, later], 20, "2026-04-01", null)), /overlap/);
  const ok = previewReassignment([current, later], 20, "2026-04-01", "2026-08-31");
  assert.ok(ok.ok && ok.truncate?.id === 1);
});

test("inverted ranges are rejected; overlap is inclusive and adjacency is fine", () => {
  assert.match(bad(previewReassignment([], 20, "2026-04-01", "2026-03-01")), /must not be before/);
  assert.equal(rangesOverlap("2026-01-01", "2026-03-31", "2026-03-31", null), true);
  assert.equal(rangesOverlap("2026-01-01", "2026-03-31", "2026-04-01", null), false);
  assert.equal(rangesOverlap("2026-01-01", null, "2030-01-01", "2030-02-01"), true);
});
