import assert from "node:assert/strict";
import test from "node:test";
import { groupNav, initials, pageTrail, roleLabel, scopeLabel } from "./navigation.ts";
import { NAV_ITEMS, NAV_SECTIONS, visibleNav } from "./permissions.ts";
import { makeUser } from "./testing.ts";

test("every menu item has a known section and an icon", () => {
  for (const item of NAV_ITEMS) {
    assert.ok((NAV_SECTIONS as readonly string[]).includes(item.section), item.path);
    assert.ok(item.icon.length > 0, item.path);
  }
});

test("groupNav keeps section order and item order and drops empty sections", () => {
  const groups = groupNav(NAV_ITEMS);
  assert.deepEqual(groups.map((g) => g.section), [...NAV_SECTIONS]);
  assert.deepEqual(groups.flatMap((g) => g.items), [...NAV_ITEMS]);   // grouping never reorders (homePath depends on order)
  const operator = groupNav(visibleNav(makeUser("PBS_OPERATOR")));
  for (const g of operator) assert.ok(g.items.length > 0);
  assert.equal(groupNav([]).length, 0);
});

test("roleLabel reads like words and keeps acronyms", () => {
  assert.equal(roleLabel("SUPER_ADMIN"), "Super admin");
  assert.equal(roleLabel("PBS_REPORT_VIEWER"), "PBS report viewer");
  assert.equal(roleLabel("REB_OPERATOR"), "REB operator");
  assert.equal(roleLabel(""), "");
});

test("scopeLabel describes every scope kind", () => {
  assert.equal(scopeLabel(makeUser("SUPER_ADMIN")), "All PBS");
  assert.equal(scopeLabel(makeUser("PBS_OPERATOR", 12)), "PBS #12");
  assert.equal(scopeLabel({ ...makeUser("PBS_REPORT_VIEWER", 12), extra_pbs_ids: [3, 4] }), "PBS #12 + 2 granted");
  assert.equal(scopeLabel({ ...makeUser("PBS_REPORT_VIEWER", 12), scope: "GRANTED", scope_pbs_id: null, extra_pbs_ids: [3] }), "1 granted PBS");
  assert.equal(scopeLabel({ ...makeUser("PBS_REPORT_VIEWER", 12), scope: "GRANTED", extra_pbs_ids: [] }), "No PBS granted");
  assert.equal(scopeLabel(makeUser("PBS_OPERATOR", null)), "No PBS assigned");
});

test("initials", () => {
  assert.equal(initials("jane.doe@example.test"), "JD");
  assert.equal(initials("ops@example.test"), "OP");
  assert.equal(initials("super_admin@example.test"), "SA");
  assert.equal(initials(""), "?");
});

test("pageTrail finds the section and page, including nested paths", () => {
  assert.deepEqual(pageTrail("/admin/tou"), { section: "Schedules", label: "TOU schedules" });
  assert.deepEqual(pageTrail("/forecasting/models/5"), { section: "Forecasting", label: "Models" });
  assert.deepEqual(pageTrail("/profile"), { section: null, label: "Profile" });
  assert.deepEqual(pageTrail("/help"), { section: null, label: "Help" });
  assert.equal(pageTrail("/nowhere"), null);
});
