import assert from "node:assert/strict";
import { test } from "node:test";
import type { UserRecord } from "../api/types.ts";
import { LIMITS, MANAGEABLE_ROLES } from "../contract/generated.ts";
import { makeUser } from "./testing.ts";
import {
  affiliationLabel, assignableRoles, buildUserPatch, canChoosePbs, EMPTY_USER_FORM, formFromUser, isLocked, isRebAdmin, isRebRole,
  isSuperAdmin, mayChangeRoleTo, parseCreateForm, roleLabel, roleNeedsPbs, userActions, validatePasswordChange,
} from "./users.ts";

const SUPER = makeUser("SUPER_ADMIN", null, 1);
const ADMIN = makeUser("PBS_ADMIN", 10, 2);
const OPERATOR = makeUser("PBS_OPERATOR", 10, 3);
const REB = makeUser("REB_ADMIN", null, 4);
const user = (over: Partial<UserRecord> = {}): UserRecord => ({
  id: 50, email: "op@example.test", full_name: "Op One", pbs_id: 10, roles: ["PBS_OPERATOR"], is_active: true,
  created_at: "2026-10-01T00:00:00Z", ...over,
});
const form = (over: Partial<typeof EMPTY_USER_FORM> = {}) => ({ ...EMPTY_USER_FORM, email: "new@example.test", full_name: "New Person", role: "PBS_OPERATOR", ...over });

test("assignable roles come straight from the contract and keep the canonical order", () => {
  assert.deepEqual(assignableRoles(SUPER), ["SUPER_ADMIN", "REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER", "PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"]);
  assert.deepEqual(assignableRoles(REB), ["REB_OPERATOR", "REB_REPORT_VIEWER", "PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"]);
  assert.deepEqual(assignableRoles(makeUser("REB_OPERATOR", null)), []);
  assert.deepEqual(assignableRoles(makeUser("REB_REPORT_VIEWER", null)), []);
  assert.deepEqual(assignableRoles(ADMIN), ["PBS_OPERATOR", "PBS_REPORT_VIEWER"]);
  assert.deepEqual(assignableRoles(OPERATOR), []);
  assert.deepEqual(assignableRoles(null), []);
  assert.deepEqual(assignableRoles({ roles: ["PBS_OPERATOR", "PBS_ADMIN"] }), ["PBS_OPERATOR", "PBS_REPORT_VIEWER"]);
  assert.deepEqual(assignableRoles({ roles: ["MADE_UP"] }), []);
  assert.deepEqual(assignableRoles(ADMIN), [...(MANAGEABLE_ROLES.PBS_ADMIN as readonly string[])]);
});

test("a PBS admin can never be offered PBS_ADMIN or SUPER_ADMIN", () => {
  assert.ok(!assignableRoles(ADMIN).includes("PBS_ADMIN"));
  assert.ok(!assignableRoles(ADMIN).includes("SUPER_ADMIN"));
});

test("role helpers", () => {
  assert.ok(isSuperAdmin(SUPER) && !isSuperAdmin(ADMIN) && !isSuperAdmin(null));
  assert.ok(roleNeedsPbs("PBS_OPERATOR") && roleNeedsPbs("PBS_REPORT_VIEWER") && roleNeedsPbs("PBS_ADMIN"));
  assert.ok(!roleNeedsPbs("SUPER_ADMIN") && !roleNeedsPbs("nonsense"));
});

test("a PBS admin creates in their own PBS: no PBS is ever sent", () => {
  const r = parseCreateForm(form({ pbs_id: "99" }), ADMIN);
  assert.ok(r.ok);
  assert.deepEqual(r.value, { email: "new@example.test", full_name: "New Person", role: "PBS_OPERATOR" });
});

test("a super admin must choose a PBS for a PBS-scoped role and none for a super admin", () => {
  const needs = parseCreateForm(form({ pbs_id: "" }), SUPER);
  assert.ok(!needs.ok && needs.errors.pbs_id);
  const ok = parseCreateForm(form({ pbs_id: "7" }), SUPER);
  assert.ok(ok.ok);
  assert.equal(ok.value.pbs_id, 7);
  const sup = parseCreateForm(form({ role: "SUPER_ADMIN", pbs_id: "" }), SUPER);
  assert.ok(sup.ok);
  assert.equal("pbs_id" in sup.value, false);
  const bad = parseCreateForm(form({ role: "SUPER_ADMIN", pbs_id: "7" }), SUPER);
  assert.ok(!bad.ok && bad.errors.pbs_id);
  const junk = parseCreateForm(form({ pbs_id: "abc" }), SUPER);
  assert.ok(!junk.ok && junk.errors.pbs_id);
});

test("create form validation: email, name, role", () => {
  const r = parseCreateForm({ ...EMPTY_USER_FORM }, SUPER);
  assert.ok(!r.ok);
  assert.equal(r.errors.email, "Required");
  assert.equal(r.errors.full_name, "Required");
  assert.equal(r.errors.role, "Choose a role");
  for (const email of ["nope", "a@b", "@b.co", "a b@c.co"]) {
    const e = parseCreateForm(form({ email, pbs_id: "7" }), SUPER);
    assert.ok(!e.ok && e.errors.email, email);
  }
  const tooLong = parseCreateForm(form({ full_name: "x".repeat(201), pbs_id: "7" }), SUPER);
  assert.ok(!tooLong.ok && tooLong.errors.full_name);
  const forbidden = parseCreateForm(form({ role: "PBS_ADMIN" }), ADMIN);
  assert.ok(!forbidden.ok && forbidden.errors.role);
  const trimmed = parseCreateForm(form({ email: "  a@b.co  ", full_name: "  Ann  ", pbs_id: "7" }), SUPER);
  assert.ok(trimmed.ok);
  assert.equal(trimmed.value.email, "a@b.co");
  assert.equal(trimmed.value.full_name, "Ann");
});

test("an edit sends only what changed, and nothing changed is an error", () => {
  const u = user();
  const same = buildUserPatch(u, formFromUser(u), ADMIN);
  assert.ok(!same.ok && same.errors.form === "Nothing was changed");
  const renamed = buildUserPatch(u, { ...formFromUser(u), full_name: "Op Two" }, ADMIN);
  assert.ok(renamed.ok);
  assert.deepEqual(renamed.value, { full_name: "Op Two" });
  const role = buildUserPatch(u, { ...formFromUser(u), role: "PBS_REPORT_VIEWER" }, ADMIN);
  assert.ok(role.ok);
  assert.deepEqual(role.value, { role: "PBS_REPORT_VIEWER" });
});

test("edits are checked against the actor's rights and role/PBS consistency", () => {
  const u = user();
  const promote = buildUserPatch(u, { ...formFromUser(u), role: "PBS_ADMIN" }, ADMIN);
  assert.ok(!promote.ok && promote.errors.role);
  const move = buildUserPatch(u, { ...formFromUser(u), pbs_id: "11" }, ADMIN);
  assert.ok(!move.ok && move.errors.pbs_id);
  const moveBySuper = buildUserPatch(u, { ...formFromUser(u), pbs_id: "11" }, SUPER);
  assert.ok(moveBySuper.ok);
  assert.deepEqual(moveBySuper.value, { pbs_id: 11 });
  const toSuperWithPbs = buildUserPatch(u, { ...formFromUser(u), role: "SUPER_ADMIN" }, SUPER);
  assert.ok(!toSuperWithPbs.ok && toSuperWithPbs.errors.pbs_id);
  const toSuper = buildUserPatch(u, { ...formFromUser(u), role: "SUPER_ADMIN", pbs_id: "" }, SUPER);
  assert.ok(toSuper.ok);
  assert.deepEqual(toSuper.value, { role: "SUPER_ADMIN", pbs_id: null });
  const clearPbs = buildUserPatch(u, { ...formFromUser(u), pbs_id: "" }, SUPER);
  assert.ok(!clearPbs.ok && clearPbs.errors.pbs_id);
  const blankName = buildUserPatch(u, { ...formFromUser(u), full_name: "  " }, SUPER);
  assert.ok(!blankName.ok && blankName.errors.full_name);
});

test("row actions mirror the backend rules", () => {
  assert.deepEqual(userActions(ADMIN, user()), ["EDIT", "DEACTIVATE", "RESET_PASSWORD"]);
  assert.deepEqual(userActions(ADMIN, user({ is_active: false })), ["EDIT", "ACTIVATE", "RESET_PASSWORD"]);
  assert.deepEqual(userActions(ADMIN, user({ roles: ["PBS_REPORT_VIEWER"] })), ["EDIT", "DEACTIVATE", "RESET_PASSWORD"]);
  assert.deepEqual(userActions(ADMIN, user({ roles: ["PBS_ADMIN"] })), []);
  assert.deepEqual(userActions(ADMIN, user({ roles: ["SUPER_ADMIN"], pbs_id: null })), []);
  assert.deepEqual(userActions(ADMIN, user({ roles: ["PBS_OPERATOR", "PBS_ADMIN"] })), []);
  assert.deepEqual(userActions(SUPER, user({ roles: ["PBS_ADMIN"] })), ["EDIT", "DEACTIVATE", "RESET_PASSWORD"]);
  assert.deepEqual(userActions(SUPER, user({ roles: [] })), ["EDIT", "DEACTIVATE", "RESET_PASSWORD"]);
  assert.deepEqual(userActions(ADMIN, user({ roles: [] })), []);
});

test("nobody is offered more than renaming on their own row", () => {
  assert.deepEqual(userActions(SUPER, user({ id: SUPER.id, roles: ["SUPER_ADMIN"], pbs_id: null })), ["EDIT"]);
  assert.deepEqual(userActions(ADMIN, user({ id: ADMIN.id, roles: ["PBS_ADMIN"] })), ["EDIT"]);
});

test("without users:manage nothing is offered, whoever the target is", () => {
  assert.deepEqual(userActions(OPERATOR, user()), []);
  assert.deepEqual(userActions(makeUser("PBS_REPORT_VIEWER", 10, 4), user()), []);
  assert.deepEqual(userActions(null, user()), []);
});

test("password change: length limits come from the contract", () => {
  const ok = { current: "old-password-1", next: "n".repeat(LIMITS.passwordMinLength), confirm: "n".repeat(LIMITS.passwordMinLength) };
  assert.deepEqual(validatePasswordChange(ok), {});
  const short = "s".repeat(LIMITS.passwordMinLength - 1);
  assert.ok(validatePasswordChange({ ...ok, next: short, confirm: short }).next);
  const long = "l".repeat(LIMITS.passwordMaxLength + 1);
  assert.ok(validatePasswordChange({ ...ok, next: long, confirm: long }).next);
  assert.ok(validatePasswordChange({ ...ok, current: "" }).current);
  assert.ok(validatePasswordChange({ ...ok, confirm: "different-but-long-enough" }).confirm);
  assert.ok(validatePasswordChange({ ...ok, current: ok.next }).next);       // same as the current password
  assert.equal(validatePasswordChange({ ...ok, next: "x".repeat(LIMITS.passwordMaxLength), confirm: "x".repeat(LIMITS.passwordMaxLength) }).next, undefined);
});

test("unlock is offered only for a locked account the actor may manage, never for oneself", () => {
  const locked = user({ locked_until: "2026-11-07T12:15:00Z" });
  assert.equal(isLocked(locked), true);
  assert.equal(isLocked(user()), false);
  assert.equal(isLocked(user({ locked_until: null })), false);
  assert.ok(userActions(ADMIN, locked).includes("UNLOCK"));
  assert.ok(userActions(SUPER, locked).includes("UNLOCK"));
  assert.ok(!userActions(ADMIN, user()).includes("UNLOCK"));                                       // not locked
  assert.deepEqual(userActions(OPERATOR, locked), []);                                             // no users:manage
  assert.deepEqual(userActions(ADMIN, user({ id: ADMIN.id, locked_until: "2026-11-07T12:15:00Z" })), ["EDIT"]);   // self
  assert.deepEqual(userActions(ADMIN, user({ roles: ["PBS_ADMIN"], locked_until: "2026-11-07T12:15:00Z" })), []);  // a peer admin
});


// ---------------------------------------------------------------- R2: REB accounts and the REB admin

test("R2 role helpers and labels", () => {
  assert.ok(isRebAdmin(REB) && !isRebAdmin(SUPER) && !isRebAdmin(ADMIN) && !isRebAdmin(null));
  assert.ok(isRebRole("REB_ADMIN") && isRebRole("REB_OPERATOR") && isRebRole("REB_REPORT_VIEWER"));
  assert.ok(!isRebRole("PBS_OPERATOR") && !isRebRole("SUPER_ADMIN"));
  assert.ok(canChoosePbs(SUPER) && canChoosePbs(REB) && !canChoosePbs(ADMIN));
  assert.deepEqual(["SUPER_ADMIN", "REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER", "PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"].map(roleLabel),
    ["Super admin", "REB admin", "REB operator", "REB report viewer", "PBS admin", "PBS operator", "PBS report viewer"]);
  const pbs = (id: number) => `PBS-${id}`;
  assert.equal(affiliationLabel({ pbs_id: 7, organization_id: null }, pbs), "PBS-7");
  assert.equal(affiliationLabel({ pbs_id: null, organization_id: 1 }, pbs), "BREB");
  assert.equal(affiliationLabel({ pbs_id: null, organization_id: null }, pbs), "");
});

test("a REB admin creates PBS accounts in any PBS and REB accounts with no PBS and never an organization", () => {
  const pbsAccount = parseCreateForm(form({ pbs_id: "11" }), REB);
  assert.ok(pbsAccount.ok);
  assert.deepEqual(pbsAccount.value, { email: "new@example.test", full_name: "New Person", role: "PBS_OPERATOR", pbs_id: 11 });
  const missing = parseCreateForm(form({ pbs_id: "" }), REB);
  assert.ok(!missing.ok && missing.errors.pbs_id);
  for (const actor of [REB, SUPER]) {
    const reb = parseCreateForm(form({ role: "REB_OPERATOR", pbs_id: "11" }), actor);   // a stale PBS choice is dropped
    assert.ok(reb.ok);
    assert.deepEqual(reb.value, { email: "new@example.test", full_name: "New Person", role: "REB_OPERATOR" });
  }
  for (const role of ["SUPER_ADMIN", "REB_ADMIN"]) {
    const r = parseCreateForm(form({ role, pbs_id: "" }), REB);
    assert.ok(!r.ok && r.errors.role, role);
  }
});

test("a REB admin is offered every action on the roles it manages and nothing on admins or itself", () => {
  for (const role of ["PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER", "REB_OPERATOR", "REB_REPORT_VIEWER"]) {
    assert.deepEqual(userActions(REB, user({ roles: [role], locked_until: "2099-01-01T00:00:00Z" })),
      ["EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK"], role);
  }
  assert.deepEqual(userActions(REB, user({ roles: ["SUPER_ADMIN"], pbs_id: null })), []);
  assert.deepEqual(userActions(REB, user({ roles: ["REB_ADMIN"], pbs_id: null })), []);
  assert.deepEqual(userActions(REB, user({ id: REB.id, roles: ["REB_ADMIN"], pbs_id: null })), []);
  assert.deepEqual(userActions(REB, user({ roles: [] })), []);
  assert.deepEqual(userActions(ADMIN, user({ roles: ["REB_OPERATOR"], pbs_id: null })), []);
});

test("R2: a REB admin never changes a role; nobody changes one across BREB and a PBS; super and PBS admins keep theirs", () => {
  const op = user();
  const rebOp = user({ roles: ["REB_OPERATOR"], pbs_id: null, organization_id: 1 });
  for (const target of [op, rebOp]) {
    for (const role of ["PBS_ADMIN", "PBS_REPORT_VIEWER", "REB_OPERATOR", "REB_REPORT_VIEWER", "SUPER_ADMIN"]) {
      if (role === target.roles[0]) continue;
      assert.equal(mayChangeRoleTo(REB, target, role), false, role);
      const r = buildUserPatch(target, { ...formFromUser(target), role, pbs_id: "" }, REB);
      assert.ok(!r.ok && r.errors.role === "A REB admin cannot change the role of an account", role);
    }
  }
  assert.ok(mayChangeRoleTo(SUPER, op, "PBS_ADMIN") && mayChangeRoleTo(SUPER, rebOp, "REB_ADMIN") && mayChangeRoleTo(ADMIN, op, "PBS_REPORT_VIEWER"));
  assert.ok(!mayChangeRoleTo(SUPER, op, "REB_OPERATOR") && !mayChangeRoleTo(SUPER, rebOp, "PBS_OPERATOR") && !mayChangeRoleTo(SUPER, rebOp, "SUPER_ADMIN"));
  const cross = buildUserPatch(op, { ...formFromUser(op), role: "REB_OPERATOR", pbs_id: "" }, SUPER);
  assert.ok(!cross.ok && cross.errors.role === "A role change cannot move an account between BREB and a PBS");
  const withinBreb = buildUserPatch(rebOp, { ...formFromUser(rebOp), role: "REB_REPORT_VIEWER" }, SUPER);
  assert.ok(withinBreb.ok);
  assert.deepEqual(withinBreb.value, { role: "REB_REPORT_VIEWER" });
  const rename = buildUserPatch(op, { ...formFromUser(op), full_name: "By REB" }, REB);
  assert.ok(rename.ok);
  assert.deepEqual(rename.value, { full_name: "By REB" });
});
