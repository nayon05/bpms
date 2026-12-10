import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import test from "node:test";
import { checkAllManuals, checkManual, manualFileName, outline, PENDING_MANUALS, ROLE_NAMES } from "./manualCheck.ts";
import { NAV_ITEMS } from "./permissions.ts";
import { ROLE_PERMISSIONS } from "../contract/generated.ts";

const MANUALS = resolve(import.meta.dirname, "../../../backend/app/features/help/manuals");

/** A minimal manual that is exactly in step for `role`. */
function minimal(role: keyof typeof ROLE_PERMISSIONS, extra = ""): string {
  const held = ROLE_PERMISSIONS[role] as readonly string[];
  const pages = NAV_ITEMS.filter((i) => (i.anyOf as readonly string[]).some((p) => held.includes(p)))
    .map((i) => `## ${i.label}\n<!-- route: ${i.path} -->\n<!-- requires: ${i.anyOf.join(", ")} -->\n\nText.\n`);
  return `# M\n<!-- role: ${role} -->\n\n${pages.join("\n")}\n${extra}`;
}

test("file names follow the backend convention", () => {
  assert.equal(manualFileName("PBS_OPERATOR"), "pbs-operator.md");
  assert.equal(manualFileName("REB_REPORT_VIEWER"), "reb-report-viewer.md");
});

test("outline reads headings, markers and links", () => {
  const o = outline("# T\n<!-- role: X -->\n## A\n\n<!-- route: /map -->\n<!-- requires: a, b -->\nSee [map](/map).\n### B\n");
  assert.equal(o.role, "X");
  assert.deepEqual(o.sections.map((s) => [s.title, s.level, s.route, s.requires]), [["A", 2, "/map", ["a", "b"]], ["B", 3, null, null]]);
  assert.deepEqual(o.links, [{ line: 7, href: "/map" }]);
});

test("a manual in step has no problems, for every role", () => {
  for (const role of ROLE_NAMES) assert.deepEqual(checkManual(role, minimal(role)), [], role);
});

test("missing, extra, duplicated and wrongly guarded pages are reported", () => {
  const role = "PBS_OPERATOR";
  const withoutMap = minimal(role).replace("## Map\n<!-- route: /map -->\n<!-- requires: master_data:read -->", "## Somewhere");
  assert.match(checkManual(role, withoutMap).join("\n"), /no section for "Map"/);
  const audit = minimal(role, "## Audit\n<!-- route: /admin/audit -->\n<!-- requires: audit:read -->\n");
  const problems = checkManual(role, audit).join("\n");
  assert.match(problems, /documents \/admin\/audit, which PBS_OPERATOR cannot open/);
  assert.match(problems, /requires audit:read, which PBS_OPERATOR does not hold/);
  assert.match(checkManual(role, minimal(role, "## Again\n<!-- route: /map -->\n<!-- requires: master_data:read -->\n")).join("\n"), /documented twice/);
  assert.match(checkManual(role, minimal(role).replace("<!-- requires: entries:write -->", "")).join("\n"), /must carry <!-- requires: entries:write -->/);
  assert.match(checkManual(role, minimal(role).replace(`role: ${role}`, "role: SUPER_ADMIN")).join("\n"), /declares role SUPER_ADMIN/);
});

test("links may only point to pages the role can open", () => {
  const problems = checkManual("PBS_OPERATOR", minimal("PBS_OPERATOR", "See [users](/admin/users) and [profile](/profile).\n"));
  assert.deepEqual(problems.map((p) => p.replace(/^.*?:\d+ /, "")), ["links to /admin/users, which PBS_OPERATOR cannot open"]);
});

test("every role needs its manual once nothing is pending", () => {
  assert.deepEqual(PENDING_MANUALS, []);                            // phase 3 delivered all seven
  const all = checkAllManuals((f) => minimal(ROLE_NAMES.find((r) => manualFileName(r) === f)!));
  assert.deepEqual(all, { problems: [], pending: [] });
  const missing = checkAllManuals((f) => (f === "pbs-operator.md" ? null : minimal(ROLE_NAMES.find((r) => manualFileName(r) === f)!)));
  assert.deepEqual(missing.problems, ["pbs-operator.md: missing (the manual for PBS_OPERATOR)"]);
});

test("the shipped manuals are in step", () => {
  const { problems } = checkAllManuals((name) => {
    const path = resolve(MANUALS, name);
    return existsSync(path) ? readFileSync(path, "utf8") : null;
  });
  assert.deepEqual(problems, []);
});
