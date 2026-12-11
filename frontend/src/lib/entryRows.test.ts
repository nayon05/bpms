import assert from "node:assert/strict";
import { test } from "node:test";
import type { EntrySummaryPeriod } from "../api/types.ts";
import { mergeBulk } from "./entryGrid.ts";
import {
  buildRowItems, buildRows, countsLabels, demandPreview, emptyValues, ENTRY_PATH, enterLinkFor, entryFilterQuery, feederPage,
  hasRowEdits, initialChoice, lateEditCount, latestEndedHour, matchesStatus, planDrawing, readEntryFilters, rememberKey, rowEditCount,
  pasteIntoRows, ROW_STATUS_LABEL, rowEditsAfterSave, rowKey, serverNowMs, STATUS_FILTERS, withRowEdit, type RowEdits, type RowEntry,
  type Values,
} from "./entryRows.ts";

// 2026-11-01, Asia/Dhaka (UTC+6). Server time 11:10: 09:00 is late, 10:00 on time, 11:00 not ended.
const period = (h: number, state: EntrySummaryPeriod["state"]): EntrySummaryPeriod => ({
  period_number: h + 1, label: `${String(h).padStart(2, "0")}:00`,
  start_at: `2026-11-01T${String(h).padStart(2, "0")}:00:00+06:00`, end_at: `2026-11-01T${String(h + 1).padStart(2, "0")}:00:00+06:00`,
  deadline_at: `2026-11-01T${String(h + 1).padStart(2, "0")}:15:00+06:00`, state,
});
const P9 = period(9, "ENDED_LATE");
const P10 = period(10, "ENDED_ON_TIME_WINDOW");
const P11 = period(11, "NOT_ENDED");
const PERIODS = [P9, P10, P11];
const F1 = { feeder_id: 1, feeder_code: "F1", assignment_id: 11 };
const F2 = { feeder_id: 2, feeder_code: "F2", assignment_id: 12 };
const utc = (h: number): string => `2026-11-01T${String(h - 6).padStart(2, "0")}:00:00Z`;   // the list API answers in UTC

const entry = (id: number, feeder: number, h: number, status: string, v: Partial<RowEntry> = {}): RowEntry => ({
  id, feeder_id: feeder, period_start_at: utc(h), status, version: 3, received_from_grid_mw: "12.400", local_generation_mw: "3.000",
  loadshed_mw: "0.500", loss_mw: "0.200", demand_mw: "16.100", demand_source: "DERIVED", ...v,
});
const vals = (r: string, g: string, s: string, l: string): Values => ({ received_from_grid_mw: r, local_generation_mw: g, loadshed_mw: s, loss_mw: l });

test("the status filter: Needs entry = ended without a value, or a draft", () => {
  assert.deepEqual(STATUS_FILTERS.map((f) => f.value), ["ALL", "NEEDS", "NOT_ENTERED", "DRAFT", "SUBMITTED", "APPROVED", "NOT_OPEN"]);
  assert.equal(matchesStatus("NOT_ENTERED", "NEEDS"), true);
  assert.equal(matchesStatus("DRAFT", "NEEDS"), true);
  assert.equal(matchesStatus("NOT_OPEN", "NEEDS"), false);
  assert.equal(matchesStatus("SUBMITTED", "NEEDS"), false);
  for (const s of ["APPROVED", "CORRECTED", "LOCKED"] as const) assert.equal(matchesStatus(s, "APPROVED"), true);
  assert.equal(matchesStatus("SUBMITTED", "APPROVED"), false);
  assert.equal(matchesStatus("LOCKED", "ALL"), true);
});

test("the demand preview is exact, never counts a missing value as zero, and a new row's blank loss is the server's 0", () => {
  assert.equal(demandPreview(vals("120", "80", "10", "5"), false), "215.000");                       // the approved example
  assert.equal(demandPreview(vals("0.1", "0.2", "0", "0"), false), "0.300");                          // no binary rounding
  assert.equal(demandPreview(vals("999999999.999", "0", "0", "0.001"), false), "1000000000.000");
  assert.equal(demandPreview(vals("12", "3", "0.5", ""), true), "15.500");
  assert.equal(demandPreview(vals("12", "3", "0.5", ""), false), null);                               // historical row, loss unknown
  assert.equal(demandPreview(vals("12", "", "0.5", "0"), true), null);
  assert.equal(demandPreview(vals("12", "-3", "0.5", "0"), true), null);
  assert.equal(demandPreview(vals("12", "3.1234", "0.5", "0"), true), null);
});

test("rows: one per feeder and period in day order, the feeder named once, statuses from entries or time", () => {
  const rows = buildRows({ feeders: [F1, F2], periods: PERIODS, entries: [entry(7, 1, 9, "SUBMITTED"), entry(8, 1, 10, "DRAFT")], edits: {}, filter: "ALL" });
  assert.deepEqual(rows.map((r) => [r.feederCode, r.period.label, r.status, r.firstOfFeeder]), [
    ["F1", "09:00", "SUBMITTED", true], ["F1", "10:00", "DRAFT", false], ["F1", "11:00", "NOT_OPEN", false],
    ["F2", "09:00", "NOT_ENTERED", true], ["F2", "10:00", "NOT_ENTERED", false], ["F2", "11:00", "NOT_OPEN", false],
  ]);
  assert.deepEqual(rows.map((r) => r.editable), [false, true, false, true, true, false]);
  assert.deepEqual(rows.map((r) => r.late), [false, false, false, true, false, false]);
  assert.equal(rows[0]?.entryId, 7);
  assert.equal(rows[0]?.demand, "16.100");                                                            // the stored, derived demand
  assert.deepEqual(rows[3]?.base, emptyValues());
  assert.equal(rows[3]?.demand, null);
});

test("rows: the status filter, superseded periods and unknown statuses", () => {
  const needs = buildRows({ feeders: [F1, F2], periods: PERIODS, entries: [entry(7, 1, 9, "SUBMITTED"), entry(8, 1, 10, "DRAFT")], edits: {}, filter: "NEEDS" });
  assert.deepEqual(needs.map((r) => `${r.feederCode} ${r.period.label}`), ["F1 10:00", "F2 09:00", "F2 10:00"]);
  assert.deepEqual(needs.map((r) => r.firstOfFeeder), [true, true, false]);                           // first SHOWN row of each feeder
  const gone = period(23, "SUPERSEDED");
  const rows = buildRows({ feeders: [F1, F2], periods: [gone], entries: [entry(9, 1, 23, "DRAFT")], edits: {}, filter: "ALL" });
  assert.deepEqual(rows.map((r) => [r.feederCode, r.editable]), [["F1", false]]);                     // kept only where an entry exists
  assert.throws(() => buildRows({ feeders: [F1], periods: [P9], entries: [entry(1, 1, 9, "PENDING")], edits: {}, filter: "ALL" }), /Unknown entry status/);
});

test("edits: only differences are kept, they apply only to editable rows and drive the preview", () => {
  const [draft] = buildRows({ feeders: [F1], periods: [P10], entries: [entry(8, 1, 10, "DRAFT")], edits: {}, filter: "ALL" });
  assert.ok(draft);
  let edits: RowEdits = withRowEdit({}, { key: draft.key, feederId: 1, period: P10, base: draft.base }, "received_from_grid_mw", "12.4");
  assert.equal(hasRowEdits(edits), false);                                                            // "12.4" == "12.400"
  edits = withRowEdit(edits, { key: draft.key, feederId: 1, period: P10, base: draft.base }, "received_from_grid_mw", "13");
  edits = withRowEdit(edits, { key: draft.key, feederId: 1, period: P10, base: draft.base }, "loss_mw", "x");
  assert.equal(rowEditCount(edits), 1);
  const [after] = buildRows({ feeders: [F1], periods: [P10], entries: [entry(8, 1, 10, "DRAFT")], edits, filter: "ALL" });
  assert.equal(after?.changed, true);
  assert.equal(after?.values.received_from_grid_mw, "13");
  assert.ok(after?.errors.loss_mw);
  assert.equal(after?.demand, null);
  edits = withRowEdit(edits, { key: draft.key, feederId: 1, period: P10, base: draft.base }, "loss_mw", "0.200");
  const [fixed] = buildRows({ feeders: [F1], periods: [P10], entries: [entry(8, 1, 10, "DRAFT")], edits, filter: "ALL" });
  assert.equal(fixed?.demand, "16.700");
  edits = withRowEdit(edits, { key: draft.key, feederId: 1, period: P10, base: draft.base }, "received_from_grid_mw", "12.400");
  assert.equal(hasRowEdits(edits), false);                                                            // back to the stored values
  // an edit left over for a row that has since been submitted elsewhere is not shown as a change
  const stale: RowEdits = { [draft.key]: { feederId: 1, periodStartAt: P10.start_at, deadlineAt: P10.deadline_at, values: { loss_mw: "9" } } };
  const [submitted] = buildRows({ feeders: [F1], periods: [P10], entries: [entry(8, 1, 10, "SUBMITTED")], edits: stale, filter: "ALL" });
  assert.equal(submitted?.changed, false);
  assert.equal(submitted?.values.loss_mw, "0.200");
});

test("row keys do not depend on how the instant is written", () => {
  assert.equal(rowKey(1, "2026-11-01T10:00:00+06:00"), rowKey(1, "2026-11-01T04:00:00Z"));
  assert.notEqual(rowKey(1, "2026-11-01T10:00:00+06:00"), rowKey(2, "2026-11-01T10:00:00+06:00"));
});

test("save items: every edited row with only its changed fields, by period start; invalid values are reported, not sent", () => {
  const k1 = rowKey(1, P9.start_at);
  const k2 = rowKey(2, P10.start_at);
  const edits: RowEdits = {
    [k1]: { feederId: 1, periodStartAt: P9.start_at, deadlineAt: P9.deadline_at, values: { received_from_grid_mw: " 5 ", loss_mw: "" } },
    [k2]: { feederId: 2, periodStartAt: P10.start_at, deadlineAt: P10.deadline_at, values: { local_generation_mw: "abc" } },
  };
  const { items, errors } = buildRowItems(edits, "2026-11-01");
  assert.deepEqual(items, [{ feeder_id: 1, entry_date: "2026-11-01", period_start_at: P9.start_at, received_from_grid_mw: "5", loss_mw: null }]);
  assert.deepEqual(errors.map((e) => [e.key, e.field]), [[k2, "local_generation_mw"]]);
  assert.equal(items.some((i) => "demand_mw" in i), false);                                           // DEM-1: never sent
  // lateness at save time: strictly after the deadline, like the server
  assert.equal(lateEditCount(edits, Date.parse("2026-11-01T10:15:00+06:00")), 0);
  assert.equal(lateEditCount(edits, Date.parse("2026-11-01T10:15:01+06:00")), 1);
  assert.equal(lateEditCount(edits, Date.parse("2026-11-01T11:16:00+06:00")), 2);
  // after a save only the rejected rows keep their edits
  const summary = mergeBulk([{ results: [{ index: 0, outcome: "rejected", entry_id: null, error: { code: "x", message: "no" } }] }], [items]);
  assert.deepEqual(Object.keys(rowEditsAfterSave(edits, summary.rejected)), [k1]);
  assert.deepEqual(rowEditsAfterSave(edits, []), {});
});

test("the server clock moves on with the local clock from the last answer", () => {
  assert.equal(serverNowMs("2026-11-01T11:10:00+06:00", 1_000, 61_000), Date.parse("2026-11-01T11:11:00+06:00"));
});

test("section summaries leave zero counts out and never show a missing schedule as zero", () => {
  assert.deepEqual(countsLabels({ feeders: 3, cells: 9, not_entered: 2, late: 1, not_open: 3, draft: 1, submitted: 2, approved: 0, corrected: 1, locked: 0 }),
    ["3 feeders", "2 not entered", "1 late", "1 draft", "2 submitted", "1 approved", "3 not open yet"]);
  assert.deepEqual(countsLabels({ feeders: 1, cells: 0, not_entered: 0, late: 0, not_open: 0, draft: 0, submitted: 0, approved: 0, corrected: 0, locked: 0 }), ["1 feeder"]);
  assert.deepEqual(countsLabels(null), ["No operational schedule on this date"]);
});

test("feeder pages of 25 and their labels", () => {
  const many = Array.from({ length: 60 }, (_, i) => i);
  assert.deepEqual([feederPage(many, 0).items.length, feederPage(many, 0).pages, feederPage(many, 0).label], [25, 3, "Feeders 1–25 of 60"]);
  assert.equal(feederPage(many, 2).label, "Feeders 51–60 of 60");
  assert.equal(feederPage(many, 9).page, 2);                                                         // clamped to the last page
  assert.equal(feederPage(many, -1).page, 0);
  assert.equal(feederPage([1, 2], 0).label, "2 feeders");
  assert.equal(feederPage([1], 0).label, "1 feeder");
  assert.equal(feederPage([], 0).label, "No feeders");
  assert.throws(() => feederPage(many, 0, 0));
});

test("the row ceiling draws open sections in order and holds the one that would pass it", () => {
  const plan = planDrawing([{ key: "a", rows: 600 }, { key: "b", rows: 500 }, { key: "c", rows: 300 }], 1000);
  assert.deepEqual([[...plan.drawn], [...plan.held], plan.total], [["a", "c"], ["b"], 900]);
  assert.deepEqual([...planDrawing([{ key: "x", rows: 1000 }]).drawn], ["x"]);                        // exactly the limit is drawn
  assert.deepEqual([...planDrawing([{ key: "x", rows: 1001 }]).held], ["x"]);
});

test("the default hour is the one that ended most recently, in Asia/Dhaka", () => {
  assert.deepEqual(latestEndedHour(Date.parse("2026-11-01T11:10:00+06:00")), { day: "2026-11-01", hour: 10 });
  assert.deepEqual(latestEndedHour(Date.parse("2026-11-01T00:10:00+06:00")), { day: "2026-10-31", hour: 23 });
  assert.deepEqual(latestEndedHour(Date.parse("2026-11-01T01:00:00+06:00")), { day: "2026-11-01", hour: 0 });
});

test("URL filters: well-formed values are read, anything else is dropped", () => {
  const ok = readEntryFilters(new URLSearchParams("zone=2&pbs=7&grid=3&feeder=40&date=2026-11-01&from=8&to=10&status=NEEDS"));
  assert.deepEqual(ok, { zone: 2, pbs: 7, grid: 3, feeder: 40, date: "2026-11-01", hourFrom: 8, hourTo: 10, status: "NEEDS" });
  const bad = readEntryFilters(new URLSearchParams("zone=0&pbs=-1&grid=3.5&feeder=x&date=2026-02-30&from=24&to=7a&status=ANY"));
  assert.deepEqual(bad, { zone: null, pbs: null, grid: null, feeder: null, date: null, hourFrom: null, hourTo: null, status: null });
  assert.deepEqual(readEntryFilters(new URLSearchParams(entryFilterQuery(ok))), ok);                  // round trip
  assert.equal(entryFilterQuery({ pbs: 7, hourFrom: 0 }), "pbs=7&from=0");                             // hour 0 is a value
});

test("the Missing data Enter link opens the feeder's missing hours with Needs entry", () => {
  const row = { entry_date: "2026-11-01", pbs_id: 7, grid_id: 3, feeder_id: 40 };
  const link = (compact: string): EntryFiltersLike => readEntryFilters(new URLSearchParams(enterLinkFor({ ...row, missing_periods_compact: compact }).split("?")[1]));
  type EntryFiltersLike = ReturnType<typeof readEntryFilters>;
  assert.ok(enterLinkFor({ ...row, missing_periods_compact: "08:00-11:00" }).startsWith(`${ENTRY_PATH}?`));
  assert.deepEqual(link("08:00-11:00"), { zone: null, pbs: 7, grid: 3, feeder: 40, date: "2026-11-01", hourFrom: 8, hourTo: 10, status: "NEEDS" });
  assert.deepEqual([link("00:00-03:00,05:00-06:00").hourFrom, link("00:00-03:00,05:00-06:00").hourTo], [0, 5]);
  assert.deepEqual([link("23:00-24:00").hourFrom, link("23:00-24:00").hourTo], [23, 23]);
  assert.deepEqual([link("10:30-11:00").hourFrom, link("10:30-11:00").hourTo], [10, 10]);              // 30-minute grid
  assert.deepEqual([link("22:00-02:00").hourFrom, link("22:00-02:00").hourTo], [22, 1]);              // a day starting in the evening
  assert.deepEqual([link("").hourFrom, link("").hourTo], [null, null]);
});

test("remembered choices are used only while still offered; a single option is chosen for the user", () => {
  assert.equal(rememberKey(5, "grid"), "bpms.entry.grid.5");
  assert.equal(initialChoice("3", [1, 3]), 3);
  assert.equal(initialChoice("9", [1, 3]), null);                                                     // no longer feeds the PBS
  assert.equal(initialChoice("9", [4]), 4);
  assert.equal(initialChoice(null, [4]), 4);
  assert.equal(initialChoice("x", [1, 3]), null);
  assert.equal(initialChoice(null, []), null);
  assert.equal(initialChoice(3, [1, 3]), 3);
  assert.equal(initialChoice(9, [1, 3]), null);
});

test("a spreadsheet block pastes across the measures and down the rows, skipping read-only rows", () => {
  const rows = buildRows({ feeders: [F1, F2], periods: [P9, P10], entries: [entry(7, 1, 10, "SUBMITTED")], edits: {}, filter: "ALL" });
  // rows: F1 09:00 (new), F1 10:00 (submitted), F2 09:00, F2 10:00
  const r = pasteIntoRows(rows, {}, { row: 0, field: "local_generation_mw" }, "1\t2\t3\t4\r\n5\t6\n7\t8\n");
  assert.deepEqual([r.applied, r.skipped], [5, 3]);              // "4" is past the last measure; row 2 (submitted) skips "5" and "6"
  const after = buildRows({ feeders: [F1, F2], periods: [P9, P10], entries: [entry(7, 1, 10, "SUBMITTED")], edits: r.edits, filter: "ALL" });
  assert.deepEqual(after[0]?.values, vals("", "1", "2", "3"));
  assert.equal(after[1]?.changed, false);
  assert.deepEqual(after[2]?.values, vals("", "7", "8", ""));
  assert.equal(pasteIntoRows(rows, {}, { row: 3, field: "loss_mw" }, "1\n2").skipped, 1);   // past the last row
  assert.equal(ROW_STATUS_LABEL.NOT_OPEN, "Not open yet");
});
