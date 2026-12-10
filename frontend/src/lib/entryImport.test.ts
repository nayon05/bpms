import assert from "node:assert/strict";
import { test } from "node:test";
import { parseCsv } from "./csvParse.ts";
import {
  DEFAULT_MAX_IMPORT_ROWS, importTemplateCsv, normalizeHeader, parseEntryImport, resolveFeeder,
} from "./entryImport.ts";

const NOW = new Date("2026-11-02T06:00:00Z"); // 2026-11-02 in Asia/Dhaka
const feeders = [{ id: 11, code: "F-A" }, { id: 12, code: "f-b" }];
const base = { feeders, now: NOW };
const H = "feeder_code,date,hour,received_from_grid_mw,loadshed_mw";

test("parseCsv: BOM, CRLF, quotes, escapes, embedded newline, blank lines", () => {
  const r = parseCsv('\uFEFFa,b\r\n"x,1","say ""hi"""\r\n\r\n"two\nlines",z\n');
  assert.equal(r.error, null);
  assert.deepEqual(r.records.map((x) => x.cells), [
    ["a", "b"], ["x,1", 'say "hi"'], ["two\nlines", "z"],
  ]);
  assert.deepEqual(r.records.map((x) => x.line), [1, 2, 4]);
});

test("parseCsv: no trailing newline, quoted empty string is a value, CR-only", () => {
  assert.deepEqual(parseCsv("a,b").records.map((x) => x.cells), [["a", "b"]]);
  assert.deepEqual(parseCsv('""\n').records.map((x) => x.cells), [[""]]);
  assert.equal(parseCsv("a\rb").records.length, 2);
});

test("parseCsv: unterminated quote is an error, semicolon delimiter detected", () => {
  assert.match(parseCsv('a,"b\n1,2').error ?? "", /Unterminated quote/);
  const r = parseCsv("a;b\n1;2");
  assert.equal(r.delimiter, ";");
  assert.deepEqual(r.records[1]?.cells, ["1", "2"]);
  assert.equal(parseCsv('"a;b",c\n').delimiter, ",");
});

test("normalizeHeader", () => {
  assert.equal(normalizeHeader(" Feeder-Code "), "feeder_code");
});

test("valid file: only filled fields; blank = unchanged; code is case-insensitive", () => {
  const r = parseEntryImport(`${H}\nF-A,2026-11-01,5,12.5,\nF-B,2026-11-01,6,,7\n`, base);
  assert.equal(r.canImport, true);
  assert.deepEqual(r.items, [
    { feeder_id: 11, entry_date: "2026-11-01", entry_hour: 5, received_from_grid_mw: "12.5" },
    { feeder_id: 12, entry_date: "2026-11-01", entry_hour: 6, loadshed_mw: "7" },
  ]);
  assert.equal(r.problems.length, 0);
});

test("alias columns and feeder_id", () => {
  const r = parseEntryImport("feeder_id,Date,Hour,Received,Loadshed\n11,2026-11-01,0,1,2\n", base);
  assert.equal(r.canImport, true);
  assert.deepEqual(r.items[0], {
    feeder_id: 11, entry_date: "2026-11-01", entry_hour: 0,
    received_from_grid_mw: "1", loadshed_mw: "2",
  });
});

test("row problems are all reported with line numbers and nothing is importable", () => {
  const text = [H, "F-A,2026-11-01,5,1,", "NOPE,2026-11-01,5,1,", "F-A,2026-13-01,5,1,",
    "F-A,2026-11-01,24,1,", "F-A,2026-11-01,7,-1,", "F-A,2026-11-01,8,1.2345,"].join("\n");
  const r = parseEntryImport(text, base);
  assert.equal(r.canImport, false);
  assert.deepEqual(r.items, []);
  assert.deepEqual(r.problems.map((p) => p.line), [3, 4, 5, 6, 7]);
  assert.match(r.problems[0]?.message ?? "", /Unknown feeder "NOPE"/);
  assert.match(r.problems[1]?.message ?? "", /Invalid date/);
  assert.match(r.problems[2]?.message ?? "", /Invalid hour/);
});

test("future dates rejected, today accepted", () => {
  const f = parseEntryImport(`${H}\nF-A,2026-11-03,1,1,\n`, base);
  assert.match(f.problems[0]?.message ?? "", /in the future/);
  assert.equal(parseEntryImport(`${H}\nF-A,2026-11-02,1,1,\n`, base).canImport, true);
});

test("duplicates are errors that name the first line (no last-one-wins)", () => {
  const r = parseEntryImport(`${H}\nF-A,2026-11-01,5,1,\nf-a,2026-11-01,5,2,\n`, base);
  assert.equal(r.canImport, false);
  assert.match(r.problems[0]?.message ?? "", /Duplicate of line 2/);
  assert.equal(r.problems[0]?.line, 3);
});

test("a demand value is always refused (DEM-1: calculated by the server), even if only that cell is filled", () => {
  const D = "feeder_code,date,hour,received_from_grid_mw,demand_mw";
  const r = parseEntryImport(`${D}\nF-A,2026-11-01,5,1,9\n`, base);
  assert.equal(r.canImport, false);
  assert.match(r.problems[0]?.message ?? "", /Demand is calculated by the server/);
  const blank = parseEntryImport(`${D}\nF-A,2026-11-01,5,1,\n`, base);           // a blank demand column is harmless
  assert.equal(blank.canImport, true);
  assert.equal(blank.items.some((i) => "demand_mw" in i), false);
  assert.equal(parseEntryImport("feeder_code,date,hour,demand\nF-A,2026-11-01,5,3\n", base).canImport, false);   // alias too
});

test("rows with no values are skipped and counted; only such rows = not importable", () => {
  const r = parseEntryImport(`${H}\nF-A,2026-11-01,5,,\nF-A,2026-11-01,6,1,\n`, base);
  assert.equal(r.skippedEmpty, 1);
  assert.equal(r.items.length, 1);
  const none = parseEntryImport(`${H}\nF-A,2026-11-01,5,,\n`, base);
  assert.equal(none.canImport, false);
  assert.equal(none.skippedEmpty, 1);
});

test("header problems: unknown, duplicate, missing, ambiguous columns", () => {
  const msgs = (t: string): string =>
    parseEntryImport(t, base).problems.map((p) => p.message).join("|");
  assert.match(
    msgs("feeder_code,date,hour,received_from_grid_mw,bogus\n"), /Unknown column "bogus"/,
  );
  assert.match(msgs("feeder_code,date,hour,demand,demand_mw\n"), /appears twice/);
  assert.match(msgs("date,hour,demand\n"), /Missing column feeder_code/);
  assert.match(msgs("feeder_code,hour,demand\n"), /Missing column date/);
  assert.match(msgs("feeder_code,date,demand\n"), /Missing column hour/);
  assert.match(msgs("feeder_code,date,hour\n"), /Missing a value column/);
  assert.match(msgs("feeder_code,feeder_id,date,hour,demand\n"), /not both/);
});

test("file-level limits and empties", () => {
  assert.match(parseEntryImport("", base).problems[0]?.message ?? "", /empty/);
  const rows = Array.from({ length: 3 }, (_, i) => `F-A,2026-11-01,${i},1,`).join("\n");
  const r = parseEntryImport(`${H}\n${rows}\n`, { ...base, maxRows: 2 });
  assert.match(r.problems[0]?.message ?? "", /Too many rows: 3 \(limit 2\)/);
  assert.equal(DEFAULT_MAX_IMPORT_ROWS, 20_000);
});

test("formula-looking text is never accepted as a number", () => {
  const r = parseEntryImport(`${H}\nF-A,2026-11-01,5,=1+1,\n`, base);
  assert.equal(r.canImport, false);
});

test("extra cells beyond the header are a problem", () => {
  const r = parseEntryImport(`${H}\nF-A,2026-11-01,5,1,,oops\n`, base);
  assert.match(r.problems[0]?.message ?? "", /Too many cells/);
});

test("template round-trips through the parser header check", () => {
  const t = importTemplateCsv();
  assert.equal(
    t,
    "feeder_code,date,hour,received_from_grid_mw,local_generation_mw,loadshed_mw,loss_mw\r\n",
  );
  const r = parseEntryImport(t, base);
  assert.equal(r.canImport, false);
  assert.equal(r.problems.length, 0);
});

test("feeder codes are per grid: bare ambiguous code is rejected, GRID/FEEDER resolves", () => {
  const many = [
    { id: 1, code: "F1", gridCode: "G1" }, { id: 2, code: "F1", gridCode: "G2" },
    { id: 3, code: "F9", gridCode: "G1" },
  ];
  assert.deepEqual(resolveFeeder("F9", many), { id: 3 });
  assert.match((resolveFeeder("f1", many) as { error: string }).error, /ambiguous/);
  assert.deepEqual(resolveFeeder(" g2 / f1 ", many), { id: 2 });
  assert.match((resolveFeeder("G3/F1", many) as { error: string }).error, /Unknown feeder/);
  assert.match((resolveFeeder("  ", many) as { error: string }).error, /empty/);
  const r = parseEntryImport(`${H}\nF1,2026-11-01,1,1,\nG2/F1,2026-11-01,1,2,\n`,
    { ...base, feeders: many });
  assert.equal(r.problems.length, 1);
  assert.equal(r.problems[0]?.line, 2);
});

test("feeders without a grid code can never match a qualified GRID/FEEDER cell", () => {
  const r = resolveFeeder("undefined/F1", [{ id: 1, code: "F1" }]);
  assert.match((r as { error: string }).error, /Unknown feeder/);
});

test("stage 10f: rows may name their period by its start instant (any grid); the identity is the instant", async () => {
  const { parseEntryImport, parsePeriodStart, importPeriodTemplateCsv } = await import("./entryImport.ts");
  const feeders = [{ id: 1, code: "F1" }];
  const now = new Date("2026-12-10T12:00:00Z");
  const csv = [
    "feeder_code,date,period_start,received_from_grid_mw",
    "F1,2026-12-10,2026-12-10T06:30+06:00,4",
    "F1,2026-12-10,2026-12-11T02:00:00+06:00,5",            // the same operational date after midnight (06:00 day start)
  ].join("\n");
  const r = parseEntryImport(csv, { feeders, now: new Date("2026-12-11T00:00:00Z") });
  assert.equal(r.canImport, true, JSON.stringify(r.problems));
  assert.deepEqual(r.items, [
    { feeder_id: 1, entry_date: "2026-12-10", period_start_at: "2026-12-10T00:30:00.000Z", received_from_grid_mw: "4" },
    { feeder_id: 1, entry_date: "2026-12-10", period_start_at: "2026-12-10T20:00:00.000Z", received_from_grid_mw: "5" },
  ]);
  // the same instant written with another offset is a duplicate
  const dup = parseEntryImport(["feeder_code,date,period_start,loss_mw", "F1,2026-12-10,2026-12-10T06:30+06:00,1",
    "F1,2026-12-10,2026-12-10T00:30Z,1"].join("\n"), { feeders, now });
  assert.equal(dup.canImport, false);
  assert.match(dup.problems[0]?.message ?? "", /Duplicate of line 2 \(same feeder and period\)/);
  // both period columns, or neither, refuse the header
  assert.match(parseEntryImport("feeder_code,date,hour,period_start,loss_mw\n", { feeders, now }).problems[0]?.message ?? "",
    /either hour or period_start/);
  assert.match(parseEntryImport("feeder_code,date,loss_mw\n", { feeders, now }).problems.map((p) => p.message).join(";"),
    /Missing column hour \(or period_start\)/);
  // a local time alone, a time off the 15-minute grid, a future period
  assert.ok("error" in parsePeriodStart("2026-12-10T06:30", now));
  assert.ok("error" in parsePeriodStart("06:30", now));
  assert.match(JSON.stringify(parsePeriodStart("2026-12-10T06:40+06:00", now)), /not the start/);
  assert.match(JSON.stringify(parsePeriodStart("2026-12-10T19:00+06:00", now)), /in the future/);
  assert.equal(importPeriodTemplateCsv().split(/\r?\n/)[0]?.split(",").slice(0, 3).join(","), "feeder_code,date,period_start");
});
