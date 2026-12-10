import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULT_BULK_CHUNK, DEFAULT_POLICY, entryApprovalNote, resolvePolicy, targetApprovalNote, timezoneNotice,
} from "./policy.ts";

const good = {
  business_timezone: "Asia/Dhaka", bulk_entry_max_items: 50,
  target_approval_require_distinct_user: true, report_default_statuses: ["APPROVED", "LOCKED"],
};

test("no /meta response means safe, explicitly unknown defaults", () => {
  for (const m of [undefined, null]) {
    const p = resolvePolicy(m);
    assert.equal(p.known, false);
    assert.equal(p.bulkChunk, DEFAULT_BULK_CHUNK);
  }
  assert.equal(resolvePolicy("nonsense" as never).known, false);
});

test("a valid response is read field by field", () => {
  const p = resolvePolicy(good);
  assert.equal(p.known, true);
  assert.equal(p.bulkChunk, 50);
  assert.equal(p.requireDistinctTargetApprover, true);
  assert.deepEqual(p.reportDefaultStatuses, ["APPROVED", "LOCKED"]);
});

test("the chunk size is only ever a whole number from 1 to 1000", () => {
  for (const bad of [0, -5, 1.5, 1001, Number.NaN, Number.POSITIVE_INFINITY, "200", null, undefined, {}]) {
    assert.equal(resolvePolicy({ ...good, bulk_entry_max_items: bad }).bulkChunk, DEFAULT_BULK_CHUNK, String(bad));
  }
  assert.equal(resolvePolicy({ ...good, bulk_entry_max_items: 1 }).bulkChunk, 1);
  assert.equal(resolvePolicy({ ...good, bulk_entry_max_items: 1000 }).bulkChunk, 1000);
});

test("non-boolean flags fall back instead of being truthy-coerced", () => {
  const p = resolvePolicy({ ...good, target_approval_require_distinct_user: "yes" });
  assert.equal(p.requireDistinctTargetApprover, false);   // default, NOT the string coerced
  assert.equal(resolvePolicy({ ...good, target_approval_require_distinct_user: "false" }).requireDistinctTargetApprover, false);
});

test("timezone and status list are validated", () => {
  assert.equal(resolvePolicy({ ...good, business_timezone: "  " }).businessTimezone, DEFAULT_POLICY.businessTimezone);
  assert.equal(resolvePolicy({ ...good, business_timezone: 5 }).businessTimezone, DEFAULT_POLICY.businessTimezone);
  assert.deepEqual(resolvePolicy({ ...good, report_default_statuses: ["A", 3, null, "B"] }).reportDefaultStatuses, ["A", "B"]);
  assert.deepEqual(resolvePolicy({ ...good, report_default_statuses: "APPROVED" }).reportDefaultStatuses, []);
});

test("demand entry is not a policy any more (DEM-1): an old server's flag is ignored", () => {
  const p = resolvePolicy({ ...good, ...({ allow_demand_entry: true } as object) });
  assert.equal("allowDemandEntry" in p, false);
});

test("timezone mismatch is reported only when the server answered and differs", () => {
  assert.equal(timezoneNotice(DEFAULT_POLICY), null);
  assert.equal(timezoneNotice(resolvePolicy(good)), null);
  const msg = timezoneNotice(resolvePolicy({ ...good, business_timezone: "UTC" }));
  assert.ok(msg);
  assert.match(msg, /server's business timezone is UTC/);
  assert.match(msg, /Asia\/Dhaka/);
});

test("the entry approval rule (D-03) is always shown; the target note still follows its own setting", () => {
  assert.match(entryApprovalNote(), /different person.*submitted/);
  assert.match(entryApprovalNote(), /corrected.*someone other than the person who corrected/);
  assert.equal("requireDistinctApprover" in resolvePolicy(good), false);       // there is no switch for it any more
  assert.equal(targetApprovalNote(resolvePolicy({ ...good, target_approval_require_distinct_user: false })), null);
  assert.match(targetApprovalNote(resolvePolicy(good)) ?? "", /different person.*created/);
});
