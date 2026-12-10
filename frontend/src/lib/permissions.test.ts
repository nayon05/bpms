import assert from "node:assert/strict";
import { test } from "node:test";
import { PERMISSIONS, ROLE_PERMISSIONS } from "../contract/generated.ts";
import {
  FORCED_PASSWORD_PATH, NAV_ITEMS, PERM, canAccessPath, can, forcedPasswordRedirect, homePath, mustChangePassword, visibleNav,
} from "./permissions.ts";
import { makeUser } from "./testing.ts";

const paths = (u: ReturnType<typeof makeUser> | null) => visibleNav(u).map((i) => i.path);

test("contract sanity: every nav permission and role permission exists in the generated vocabulary", () => {
  const all = new Set<string>(Object.values(PERMISSIONS));
  for (const item of NAV_ITEMS) for (const p of item.anyOf) assert.ok(all.has(p), `${item.path} -> ${p}`);
  for (const perms of Object.values(ROLE_PERMISSIONS)) for (const p of perms) assert.ok(all.has(p));
});

test("super admin sees every page", () => {
  assert.deepEqual(paths(makeUser("SUPER_ADMIN")), NAV_ITEMS.map((i) => i.path));
});

test("operators enter data but never see pipeline status or approval-only pages", () => {
  const p = paths(makeUser("PBS_OPERATOR"));
  assert.ok(p.includes("/entries/enter") && p.includes("/forecast") && p.includes("/reports"));
  assert.ok(!p.includes("/forecasting/status"));
});

test("report viewers are read-only: no entry screen", () => {
  const p = paths(makeUser("PBS_REPORT_VIEWER"));
  assert.ok(!p.includes("/entries/enter"));
  assert.ok(p.includes("/reports") && p.includes("/entries/review"));
});

test("an account without data scope sees no navigation and lands on the profile", () => {
  const nobody = makeUser("PBS_ADMIN", null);
  assert.equal(nobody.scope, "NONE");
  assert.deepEqual(paths(nobody), []);
  assert.equal(homePath(nobody), "/profile");
  assert.equal(canAccessPath(nobody, "/forecast"), false);
  assert.equal(canAccessPath(nobody, "/profile"), true);
});

test("route guard decisions", () => {
  const op = makeUser("PBS_OPERATOR");
  assert.equal(canAccessPath(op, "/forecast"), true);
  assert.equal(canAccessPath(op, "/forecasting/status"), false);
  assert.equal(canAccessPath(op, "/entries/enter/anything"), true);   // nested paths inherit the parent rule
  assert.equal(canAccessPath(makeUser("PBS_REPORT_VIEWER"), "/entries/enter"), false);
  assert.equal(canAccessPath(null, "/forecast"), false);
  assert.equal(canAccessPath(null, "/profile"), false);                // unauthenticated is never allowed
  assert.equal(homePath(makeUser("SUPER_ADMIN")), "/forecast");
});

test("can() handles null users and unknown permissions", () => {
  assert.equal(can(null, PERM.ENTRIES_READ), false);
  assert.equal(can(makeUser("PBS_REPORT_VIEWER"), PERM.FORECAST_PROMOTE), false);
  assert.equal(can(makeUser("SUPER_ADMIN"), PERM.FORECAST_PROMOTE), true);
});

const forced = (role: "SUPER_ADMIN" | "PBS_ADMIN" | "PBS_OPERATOR" | "PBS_REPORT_VIEWER") => ({ ...makeUser(role), must_change_password: true });

test("a temporary password leaves no navigation and only the profile page, whatever the role", () => {
  for (const role of ["SUPER_ADMIN", "PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"] as const) {
    const u = forced(role);
    assert.deepEqual(visibleNav(u), [], role);
    assert.equal(homePath(u), "/profile", role);
    assert.equal(canAccessPath(u, "/profile"), true, role);
    for (const item of NAV_ITEMS) assert.equal(canAccessPath(u, item.path), false, `${role} ${item.path}`);
    assert.equal(canAccessPath(u, "/anything/else"), false, role);
  }
});

test("the same people are unaffected once the flag is false or absent", () => {
  for (const role of ["SUPER_ADMIN", "PBS_OPERATOR"] as const) {
    const base = makeUser(role);
    assert.deepEqual(visibleNav({ ...base, must_change_password: false }), visibleNav(base));
    assert.equal(canAccessPath({ ...base, must_change_password: false }, "/entries/review"), canAccessPath(base, "/entries/review"));
    assert.equal(mustChangePassword(base), false);
    assert.equal(mustChangePassword({ ...base, must_change_password: false }), false);
  }
  assert.equal(mustChangePassword(null), false);
  assert.equal(mustChangePassword(undefined), false);
});

test("the redirect target is the profile page, never a loop, and null when nothing is needed", () => {
  const u = forced("PBS_OPERATOR");
  assert.equal(FORCED_PASSWORD_PATH, "/profile");
  assert.equal(forcedPasswordRedirect(u, "/entries/enter"), "/profile");
  assert.equal(forcedPasswordRedirect(u, "/"), "/profile");
  assert.equal(forcedPasswordRedirect(u, "/profile"), null);          // already there: no redirect loop
  assert.equal(forcedPasswordRedirect(makeUser("PBS_OPERATOR"), "/entries/enter"), null);
  assert.equal(forcedPasswordRedirect(null, "/entries/enter"), null);
});

