import assert from "node:assert/strict";
import { test } from "node:test";
import type { EntryLike } from "./entryGrid.ts";
import { buildTimeline, buildTransition, bulkOptions, currentValues, planBulk, transitionErrorHint, type RevisionLike } from "./entryReview.ts";
import { makeUser } from "./testing.ts";
import { actionsFor } from "./workflow.ts";

const entry = (status: string, v: Partial<EntryLike> = {}): EntryLike => ({
  id: 1, feeder_id: 1, entry_hour: 0, status, version: 4,
  received_from_grid_mw: "10.000", local_generation_mw: null, loadshed_mw: null, demand_mw: "12.000", loss_mw: null, ...v,
});
const hint = (status: string, action: string) => {
  const h = actionsFor(status, makeUser("SUPER_ADMIN")).find((a) => a.action === action);
  assert.ok(h, `${action} from ${status}`);
  return h;
};
const input = (reason = "", over: Record<string, string> = {}) => ({ reason, values: { ...currentValues(entry("APPROVED")), ...over } });

test("simple actions carry the entry version and no reason or values", () => {
  const r = buildTransition(hint("DRAFT", "SUBMIT"), entry("DRAFT"), input());
  assert.deepEqual(r, { ok: true, body: { action: "SUBMIT", version: 4 } });
});

test("reasons are required where the backend requires them, and trimmed", () => {
  const bad = buildTransition(hint("SUBMITTED", "RETURN"), entry("SUBMITTED"), input("  "));
  assert.ok(!bad.ok && /at least 3/.test(bad.errors.reason ?? ""));
  assert.ok(!buildTransition(hint("LOCKED", "UNLOCK"), entry("LOCKED"), input("ab")).ok);
  const ok = buildTransition(hint("SUBMITTED", "RETURN"), entry("SUBMITTED"), input("  check meter  "));
  assert.deepEqual(ok, { ok: true, body: { action: "RETURN", version: 4, reason: "check meter" } });
});

test("a correction needs a reason AND at least one changed value; only changed fields are sent", () => {
  const h = hint("APPROVED", "CORRECT");
  const none = buildTransition(h, entry("APPROVED"), input("meter re-read"));
  assert.ok(!none.ok && /at least one value/.test(none.errors.values ?? ""));
  const same = buildTransition(h, entry("APPROVED"), input("meter re-read", { received_from_grid_mw: "10" }));   // 10 == 10.000
  assert.ok(!same.ok && same.errors.values);
  // DEM-1: demand is derived by the server, so a demand value in the input is never sent
  const ok = buildTransition(h, entry("APPROVED"), input("meter re-read", { received_from_grid_mw: "10.5", demand_mw: "" }));
  assert.deepEqual(ok, { ok: true, body: { action: "CORRECT", version: 4, reason: "meter re-read", values: { received_from_grid_mw: "10.5" } } });
  const onlyDemand = buildTransition(h, entry("APPROVED"), input("meter re-read", { demand_mw: "99" }));
  assert.ok(!onlyDemand.ok && onlyDemand.errors.values);                          // changing demand alone is no correction
  const cleared = buildTransition(h, entry("APPROVED"), input("meter re-read", { received_from_grid_mw: "" }));
  assert.deepEqual(cleared, { ok: true, body: { action: "CORRECT", version: 4, reason: "meter re-read", values: { received_from_grid_mw: null } } });
  const noReason = buildTransition(h, entry("APPROVED"), input("", { received_from_grid_mw: "11" }));
  assert.ok(!noReason.ok && noReason.errors.reason);
});

test("invalid correction values are reported per field", () => {
  const r = buildTransition(hint("APPROVED", "CORRECT"), entry("APPROVED"), input("fix typo", { loadshed_mw: "-3", local_generation_mw: "abc" }));
  assert.ok(!r.ok);
  assert.ok(r.errors.loadshed_mw && r.errors.local_generation_mw);
  assert.equal(r.errors.values, undefined);                                   // the specific errors replace the generic one
});

test("bulk plan runs only what is allowed and explains the rest", () => {
  const plan = planBulk([entry("SUBMITTED", { id: 1 }), entry("DRAFT", { id: 2 }), entry("LOCKED", { id: 3 })], "APPROVE");
  assert.deepEqual(plan.runnable.map((e) => e.id), [1]);
  assert.equal(plan.skipped.length, 2);
  assert.match(plan.skipped[0]?.why ?? "", /draft/);
  const needsReason = planBulk([entry("SUBMITTED")], "RETURN");
  assert.equal(needsReason.runnable.length, 0);
  assert.match(needsReason.skipped[0]?.why ?? "", /reason or new values/);
});

test("bulk options depend on the user's permissions", () => {
  const sel = [entry("SUBMITTED", { id: 1 }), entry("SUBMITTED", { id: 2 }), entry("APPROVED", { id: 3 })];
  const admin = bulkOptions(sel, makeUser("PBS_ADMIN")).map((o) => `${o.action}:${o.runnable}`).sort();
  assert.deepEqual(admin, ["APPROVE:2", "LOCK:1"]);                           // RETURN and CORRECT need a reason: not bulk
  assert.deepEqual(bulkOptions(sel, makeUser("PBS_OPERATOR")), []);
  assert.deepEqual(bulkOptions([], makeUser("SUPER_ADMIN")), []);
});

test("error wording", () => {
  assert.match(transitionErrorHint({ status: 409, message: "The entry was modified by someone else; reload and retry" }), /Someone else changed/);
  assert.equal(transitionErrorHint({ status: 409, message: "Action LOCK is not allowed while the entry is DRAFT" }), "Action LOCK is not allowed while the entry is DRAFT");
  assert.match(transitionErrorHint({ status: 403, message: "Permission denied" }), /different person/);
  assert.match(transitionErrorHint({ status: 404, message: "x" }), /not available/);
});

const rev = (no: number, status: string, received: string | null, extra: Partial<RevisionLike> = {}): RevisionLike => ({
  revision_no: no, received_from_grid_mw: received, local_generation_mw: null, loadshed_mw: null, demand_mw: null, loss_mw: null,
  status, changed_by: 1, change_reason: null, recorded_at: `2026-01-10T0${no}:00:00Z`, ...extra,
});

test("timeline shows what changed between revisions, in order", () => {
  const t = buildTimeline([
    rev(3, "CORRECTED", "11.000", { change_reason: "meter re-read" }), rev(1, "DRAFT", "10.000"), rev(2, "SUBMITTED", "10.000"),
  ]);
  assert.deepEqual(t.map((x) => x.revisionNo), [1, 2, 3]);
  assert.equal(t[0]?.isFirst, true);
  assert.deepEqual(t[0]?.changes, [{ field: "received_from_grid_mw", from: null, to: "10.000" }]);
  assert.deepEqual(t[1]?.changes, []);                                         // status-only revision
  assert.equal(t[1]?.statusFrom, "DRAFT");
  assert.deepEqual(t[2]?.changes, [{ field: "received_from_grid_mw", from: "10.000", to: "11.000" }]);
  assert.equal(t[2]?.reason, "meter re-read");
  assert.deepEqual(buildTimeline([]), []);
});

test("a value cleared to null is shown as a change", () => {
  const t = buildTimeline([rev(1, "DRAFT", "5.000"), rev(2, "DRAFT", null)]);
  assert.deepEqual(t[1]?.changes, [{ field: "received_from_grid_mw", from: "5.000", to: null }]);
});

test("planBulk keeps the caller's richer entry type and the very same objects", () => {
  const rich = [{ ...entry("SUBMITTED", { id: 7 }), entry_date: "2026-11-01" }];
  const plan = planBulk(rich, "APPROVE");
  const date: string | undefined = plan.runnable[0]?.entry_date; // compile-time: not narrowed to EntryLike
  assert.equal(date, "2026-11-01");
  assert.equal(plan.runnable[0], rich[0]);
});

test("the timeline marks late writes and keeps the server receive time, and tolerates revisions without the new fields", () => {
  const t = buildTimeline([
    rev(1, "DRAFT", "1.000"),
    rev(2, "DRAFT", "2.000", { change_reason: "link down", is_late_write: true, server_received_at: "2026-11-01T08:00:00Z" }),
  ]);
  assert.equal(t[0]?.lateWrite, false); assert.equal(t[0]?.receivedAt, null);
  assert.equal(t[1]?.lateWrite, true); assert.equal(t[1]?.receivedAt, "2026-11-01T08:00:00Z"); assert.equal(t[1]?.reason, "link down");
});

test("the timeline shows where each demand value came from (DEM-1: entered history, then calculated)", () => {
  const rev = (n: number, demand: string | null, source: "ENTERED" | "DERIVED", loss: string | null): RevisionLike => ({
    revision_no: n, received_from_grid_mw: "80.000", local_generation_mw: "120.000", loadshed_mw: "10.000", demand_mw: demand, loss_mw: loss,
    status: n === 1 ? "APPROVED" : "CORRECTED", changed_by: 1, change_reason: null, recorded_at: "2026-01-10T00:00:00Z", demand_source: source,
  });
  const t = buildTimeline([rev(2, "216.000", "DERIVED", "6.000"), rev(1, "12.000", "ENTERED", "5.000")]);
  const demand = t[1]?.changes.find((c) => c.field === "demand_mw");
  assert.deepEqual(demand, { field: "demand_mw", from: "12.000", to: "216.000", fromSource: "ENTERED", toSource: "DERIVED" });
  assert.deepEqual(t[1]?.changes.find((c) => c.field === "loss_mw"), { field: "loss_mw", from: "5.000", to: "6.000" });
});
