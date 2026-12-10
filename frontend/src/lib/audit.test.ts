import assert from "node:assert/strict";
import { test } from "node:test";
import { auditActionLabel, buildAuditQuery, diffAudit, EMPTY_AUDIT_FILTERS, formatAuditValue, REDACTED, type AuditFilterForm } from "./audit.ts";

const f = (over: Partial<AuditFilterForm> = {}): AuditFilterForm => ({ ...EMPTY_AUDIT_FILTERS, ...over });
const DASH = "\u2014";

test("no filters gives an empty query", () => {
  assert.deepEqual(buildAuditQuery(f()), { ok: true, query: {} });
});

test("text filters are trimmed, blanks dropped, and the actor becomes a number", () => {
  const r = buildAuditQuery(f({ entity_type: " user ", entity_id: "  ", action_prefix: "user.", request_id: "abc-123", actor_user_id: " 7 " }));
  assert.ok(r.ok);
  assert.deepEqual(r.query, { entity_type: "user", action_prefix: "user.", request_id: "abc-123", actor_user_id: 7 });
});

test("characters the server rejects are caught before the request", () => {
  for (const key of ["entity_type", "entity_id", "action_prefix", "request_id"] as const) {
    for (const bad of ["a b", "x;drop", "a%b", "it's", "a/b"]) {
      const r = buildAuditQuery(f({ [key]: bad }));
      assert.ok(!r.ok && r.errors[key], `${key} ${bad}`);
    }
  }
  assert.ok(!buildAuditQuery(f({ entity_type: "x".repeat(101) })).ok);
  assert.ok(!buildAuditQuery(f({ request_id: "x".repeat(65) })).ok);
  assert.ok(buildAuditQuery(f({ entity_type: "x".repeat(100) })).ok);
});

test("actor must be a positive whole number", () => {
  for (const bad of ["0", "-1", "1.5", "abc", "1e3"]) {
    const r = buildAuditQuery(f({ actor_user_id: bad }));
    assert.ok(!r.ok && r.errors.actor_user_id, bad);
  }
});

test("dates become a half-open range over whole Dhaka days: the end date is inclusive for the person", () => {
  const r = buildAuditQuery(f({ date_from: "2026-10-01", date_to: "2026-10-03" }));
  assert.ok(r.ok);
  assert.equal(r.query["occurred_from"], "2026-10-01T00:00:00+06:00");
  assert.equal(r.query["occurred_to"], "2026-10-04T00:00:00+06:00");
  const one = buildAuditQuery(f({ date_from: "2026-10-31", date_to: "2026-10-31" }));
  assert.ok(one.ok);
  assert.equal(one.query["occurred_to"], "2026-11-01T00:00:00+06:00");           // crosses the month end
  const year = buildAuditQuery(f({ date_to: "2026-12-31" }));
  assert.ok(year.ok);
  assert.equal(year.query["occurred_to"], "2027-01-01T00:00:00+06:00");
  assert.equal("occurred_from" in year.query, false);
});

test("date errors", () => {
  const rev = buildAuditQuery(f({ date_from: "2026-10-05", date_to: "2026-10-01" }));
  assert.ok(!rev.ok && rev.errors.date_to);
  assert.ok(!buildAuditQuery(f({ date_from: "2026-13-40" })).ok);
  assert.ok(!buildAuditQuery(f({ date_to: "yesterday" })).ok);
  assert.ok(buildAuditQuery(f({ date_from: "2026-10-05", date_to: "2026-10-05" })).ok);
});

test("known actions get a label; unknown ones are shown exactly as recorded", () => {
  assert.equal(auditActionLabel("user.create"), "User created");
  assert.equal(auditActionLabel("user.deactivate"), "User deactivated");
  assert.match(auditActionLabel("auth.change_password_failed"), /refused/);
  assert.equal(auditActionLabel("pbs.update"), "pbs.update");
  assert.equal(auditActionLabel(""), "");
});

test("value formatting keeps absence, null and text distinct", () => {
  assert.equal(formatAuditValue(undefined), DASH);
  assert.equal(formatAuditValue(null), "null");
  assert.equal(formatAuditValue("abc"), "abc");
  assert.equal(formatAuditValue(5), "5");
  assert.equal(formatAuditValue(false), "false");
  assert.equal(formatAuditValue({ a: 1 }), '{"a":1}');
  assert.equal(formatAuditValue(["x", 2]), '["x",2]');
});

test("a creation lists every new field; a removal every old one", () => {
  const created = diffAudit(null, { email: "a@b.co", is_active: true });
  assert.deepEqual(created.map((r) => [r.field, r.before, r.after]), [["email", DASH, "a@b.co"], ["is_active", DASH, "true"]]);
  const removed = diffAudit({ x: 1 }, null);
  assert.deepEqual(removed.map((r) => [r.field, r.before, r.after]), [["x", "1", DASH]]);
  assert.deepEqual(diffAudit(null, null), []);
});

test("an update lists only what changed, sorted, including nested and array values", () => {
  const rows = diffAudit(
    { full_name: "N", roles: ["PBS_OPERATOR"], is_active: true, pbs_id: 10, nested: { a: 1 } },
    { full_name: "N2", roles: ["PBS_REPORT_VIEWER"], is_active: true, pbs_id: 10, nested: { a: 1 } },
  );
  assert.deepEqual(rows.map((r) => r.field), ["full_name", "roles"]);
  assert.equal(rows[1]?.before, '["PBS_OPERATOR"]');
  assert.equal(rows[1]?.after, '["PBS_REPORT_VIEWER"]');
  assert.deepEqual(diffAudit({ a: 1 }, { a: 1 }), []);
});

test("redacted values are flagged and are never turned into something else", () => {
  const rows = diffAudit({ token: REDACTED }, { token: REDACTED, note: "x" });
  assert.deepEqual(rows.map((r) => r.field), ["note"]);                      // equal redactions are not a "change"
  const changed = diffAudit({ secret: "old" }, { secret: REDACTED });
  assert.equal(changed[0]?.redacted, true);
  assert.equal(changed[0]?.after, REDACTED);
});

test("null vs absent is a real difference in the log and is shown as one", () => {
  const rows = diffAudit({ a: null }, {});
  assert.deepEqual(rows.map((r) => [r.before, r.after]), [["null", DASH]]);
});
