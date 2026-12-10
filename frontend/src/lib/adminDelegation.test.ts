import assert from "node:assert/strict";
import test from "node:test";
import { PERMISSIONS } from "../contract/generated.ts";
import { canManageAdminDelegation, changeProblem, diff, grantsFrom, keysOf } from "./adminDelegation.ts";
import { makeUser } from "./testing.ts";
import type { UserRecord } from "../api/types.ts";
import { assignableRoles, delegationFrom, FULL_DELEGATION, mayDo, parseCreateForm, userActions, buildUserPatch } from "./users.ts";

const ROLES = ["PBS_OPERATOR", "PBS_REPORT_VIEWER"];
const ACTIONS = ["CREATE", "EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK"];
const rec = (role: string, o: Partial<UserRecord> = {}): UserRecord => ({
  id: 20, email: "x@example.test", full_name: "X", pbs_id: 7, roles: [role], is_active: true, created_at: "2026-01-01T00:00:00Z", ...o,
});

test("only a Super Admin holding the permission manages the delegation", () => {
  assert.equal(canManageAdminDelegation(makeUser("SUPER_ADMIN", null)), true);
  assert.equal(canManageAdminDelegation(makeUser("PBS_ADMIN")), false);
  const noPerm = { ...makeUser("SUPER_ADMIN", null), permissions: [] };
  assert.equal(canManageAdminDelegation(noPerm), false);
  assert.equal(canManageAdminDelegation(null), false);
  assert.equal(PERMISSIONS.ADMIN_DELEGATION_MANAGE, "admin_delegation:manage");
});

test("the body lists checked cells in role-then-action order; diff and problems", () => {
  const checked = new Set(["PBS_REPORT_VIEWER:UNLOCK", "PBS_OPERATOR:EDIT", "PBS_OPERATOR:CREATE"]);
  assert.deepEqual(grantsFrom(checked, ROLES, ACTIONS), [
    { role: "PBS_OPERATOR", action: "CREATE" }, { role: "PBS_OPERATOR", action: "EDIT" }, { role: "PBS_REPORT_VIEWER", action: "UNLOCK" }]);
  const current = keysOf([{ role: "PBS_OPERATOR", action: "EDIT" }, { role: "PBS_REPORT_VIEWER", action: "EDIT" }]);
  assert.deepEqual(diff(current, checked), { added: ["PBS_OPERATOR:CREATE", "PBS_REPORT_VIEWER:UNLOCK"], removed: ["PBS_REPORT_VIEWER:EDIT"] });
  assert.equal(changeProblem(current, new Set(current), "good reason"), "Nothing has changed.");
  assert.match(changeProblem(current, checked, "  a ") ?? "", /at least 3/);
  assert.match(changeProblem(current, checked, "x".repeat(501)) ?? "", /at most 500/);
  assert.equal(changeProblem(current, checked, "board decision"), null);
});

test("mayDo mirrors the server: super admin unlimited, PBS admin per cell, admin roles never delegable", () => {
  const forged = new Set([...FULL_DELEGATION, "PBS_ADMIN:CREATE", "SUPER_ADMIN:EDIT"]);
  const pa = makeUser("PBS_ADMIN");
  assert.equal(mayDo(pa, "PBS_ADMIN", "CREATE", forged), false);
  assert.equal(mayDo(pa, "SUPER_ADMIN", "EDIT", forged), false);
  assert.equal(mayDo(pa, "PBS_OPERATOR", "EDIT", new Set(["PBS_OPERATOR:CREATE"])), false);
  assert.equal(mayDo(makeUser("SUPER_ADMIN", null), "PBS_ADMIN", "RESET_PASSWORD", new Set()), true);
  assert.equal(mayDo(makeUser("PBS_OPERATOR"), "PBS_OPERATOR", "EDIT", FULL_DELEGATION), false);
  assert.equal(FULL_DELEGATION.size, 10);
});

test("assignable roles and the create form need CREATE on the role", () => {
  const pa = makeUser("PBS_ADMIN");
  const onlyViewer = delegationFrom([{ role: "PBS_REPORT_VIEWER", action: "CREATE" }]);
  assert.deepEqual(assignableRoles(pa, onlyViewer), ["PBS_REPORT_VIEWER"]);
  assert.deepEqual(assignableRoles(pa), ["PBS_OPERATOR", "PBS_REPORT_VIEWER"]);     // default = baseline
  assert.deepEqual(assignableRoles(pa, new Set()), []);
  const form = { email: "n@example.test", full_name: "N", role: "PBS_OPERATOR", pbs_id: "" };
  assert.equal(parseCreateForm(form, pa, onlyViewer).ok, false);
  assert.equal(parseCreateForm({ ...form, role: "PBS_REPORT_VIEWER" }, pa, onlyViewer).ok, true);
});

test("R2: the edit form never changes a role, whatever the delegation allows", () => {
  const pa = makeUser("PBS_ADMIN");
  const op = rec("PBS_OPERATOR");
  const form = { email: op.email, full_name: op.full_name, role: "PBS_REPORT_VIEWER", pbs_id: "7" };
  const all = delegationFrom([{ role: "PBS_OPERATOR", action: "EDIT" }, { role: "PBS_REPORT_VIEWER", action: "CREATE" }]);
  const r = buildUserPatch(op, form, pa, all);
  assert.ok(!r.ok && r.errors.role === "The role of an existing account cannot be changed");
});

test("row actions follow the delegation cell by cell; reactivating uses DEACTIVATE; unlock only when locked", () => {
  const pa = makeUser("PBS_ADMIN", 7, 2);
  const d = delegationFrom([{ role: "PBS_OPERATOR", action: "DEACTIVATE" }, { role: "PBS_OPERATOR", action: "UNLOCK" }]);
  assert.deepEqual(userActions(pa, rec("PBS_OPERATOR"), d), ["DEACTIVATE"]);
  assert.deepEqual(userActions(pa, rec("PBS_OPERATOR", { is_active: false }), d), ["ACTIVATE"]);
  assert.deepEqual(userActions(pa, rec("PBS_OPERATOR", { locked_until: "2026-12-09T10:00:00Z" }), d), ["DEACTIVATE", "UNLOCK"]);
  assert.deepEqual(userActions(pa, rec("PBS_REPORT_VIEWER"), d), []);
  assert.deepEqual(userActions(pa, rec("PBS_OPERATOR"), delegationFrom([{ role: "PBS_OPERATOR", action: "RESET_PASSWORD" }])), ["RESET_PASSWORD"]);
  assert.deepEqual(userActions(pa, rec("PBS_ADMIN", { id: 2 }), new Set()), ["EDIT"]);            // renaming oneself is never delegated away
  assert.deepEqual(userActions(makeUser("SUPER_ADMIN", null), rec("PBS_OPERATOR"), new Set()), ["EDIT", "DEACTIVATE", "RESET_PASSWORD"]);
});
