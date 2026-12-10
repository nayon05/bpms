import assert from "node:assert/strict";
import test from "node:test";
import type { ManualSection } from "../api/types.ts";
import { blockText, fallbackMessage, linkablePath, searchSections, sectionText } from "./helpManual.ts";
import { makeUser } from "./testing.ts";

const t = (text: string) => ({ kind: "text" as const, text });
const section = (id: string, level: number, body: string): ManualSection => ({
  id, title: id.replace(/-/g, " "), level, route: null, blocks: [{ kind: "paragraph", spans: [t(body)] }],
});
const SECTIONS = [
  section("hourly-entry", 2, "Record values"),
  section("importing-a-csv-file", 3, "Download template"),
  section("submitting", 3, "Send the day for approval"),
  section("reports", 2, "Export to Excel"),
];

test("blockText and sectionText flatten every block kind", () => {
  assert.equal(blockText({ kind: "list", ordered: true, items: [[t("a")], [t("b"), { kind: "strong", text: "c" }]] }), "a bc");
  assert.equal(blockText({ kind: "table", header: [[t("H")]], rows: [[[t("r1")]], [[t("r2")]]] }), "H r1 r2");
  assert.equal(blockText({ kind: "note", spans: [t("n")] }), "n");
  assert.equal(sectionText(SECTIONS[0]!), "hourly entry Record values");
});

test("searchSections matches all words, keeps order, and brings the parent of a matching subsection", () => {
  assert.equal(searchSections(SECTIONS, "  ").length, 4);
  assert.deepEqual(searchSections(SECTIONS, "TEMPLATE").map((s) => s.id), ["hourly-entry", "importing-a-csv-file"]);
  assert.deepEqual(searchSections(SECTIONS, "excel export").map((s) => s.id), ["reports"]);
  assert.deepEqual(searchSections(SECTIONS, "record").map((s) => s.id), ["hourly-entry"]);   // a parent alone, not its children
  assert.deepEqual(searchSections(SECTIONS, "excel approval"), []);
});

test("fallback messages never point to another role's manual", () => {
  for (const r of ["no_single_role", "not_available", null] as const) {
    const m = fallbackMessage(r);
    assert.ok(m.length > 20);
    assert.doesNotMatch(m, /SUPER_ADMIN|other role|another role/i);
  }
});

test("links are clickable only for pages the user may open", () => {
  const operator = makeUser("PBS_OPERATOR", 7);
  assert.equal(linkablePath(operator, "/entries/enter"), "/entries/enter");
  assert.equal(linkablePath(operator, "/profile"), "/profile");
  assert.equal(linkablePath(operator, "/admin/audit"), null);
  assert.equal(linkablePath(operator, "//evil.test/x"), null);
  assert.equal(linkablePath(operator, "https://evil.test"), null);
  assert.equal(linkablePath(operator, null), null);
  assert.equal(linkablePath({ ...operator, must_change_password: true }, "/entries/enter"), null);
});
