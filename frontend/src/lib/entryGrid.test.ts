import assert from "node:assert/strict";
import { test } from "node:test";
import {
  applyEdits, buildGridModel, chunk, cellId, editKey, editsAfterSave, hasEdits, isCellEditable, mergeBulk, moveCell, parseEditKey,
  pasteIntoEdits, planSubmissions, revertEdit, valueAt, withEdit, type EntryLike,
  columnOf,
  withoutField,
} from "./entryGrid.ts";
import { buildBulkItems, sameMw, type BulkEntryItem } from "./entryValidation.ts";

const entry = (id: number, feeder_id: number, entry_hour: number, status = "DRAFT", received: string | null = null, version = 1): EntryLike => ({
  id, feeder_id, entry_hour, status, version, received_from_grid_mw: received, local_generation_mw: null, loadshed_mw: null, demand_mw: null, loss_mw: null,
});

test("chunking", () => {
  assert.deepEqual(chunk([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]]);
  assert.deepEqual(chunk([], 200), []);
  assert.equal(chunk(Array.from({ length: 401 }, (_, i) => i), 200).length, 3);
  assert.throws(() => chunk([1], 0));
});

test("'13' equals '13.000' so retyping the same number is not a change", () => {
  assert.equal(sameMw("13", "13.000"), true);
  assert.equal(sameMw("", " "), true);
  assert.equal(sameMw("13", ""), false);
  assert.equal(sameMw("0", ""), false);                                   // zero is a real value, empty is not
  assert.equal(sameMw("abc", "abc"), true);
  const base = buildGridModel([1], [entry(10, 1, 0, "DRAFT", "13.000")]);
  const edited = applyEdits(base.rows, withEdit({}, base.rows, 1, 0, "received_from_grid_mw", "13"));
  assert.deepEqual(buildBulkItems("2026-01-10", edited, base.rows).items, []);
});

test("grid model: all 24 hours per feeder, existing entries filled in, foreign feeders ignored", () => {
  const m = buildGridModel([1, 2], [entry(10, 1, 3, "APPROVED", "5.500"), entry(11, 99, 0, "DRAFT", "1")]);
  assert.equal(m.rows.length, 2);
  assert.equal(Object.keys(m.rows[0]?.hours ?? {}).length, 24);
  assert.equal(m.rows[0]?.hours[3]?.received_from_grid_mw, "5.500");
  assert.equal(m.rows[1]?.hours[3]?.received_from_grid_mw, "");
  assert.deepEqual(m.meta.get(cellId(1, 3)), { id: 10, version: 1, status: "APPROVED", hasValue: true, demandEntered: false });
  assert.equal(m.meta.has(cellId(99, 0)), false);
});

test("only missing entries and DRAFTs are editable", () => {
  const m = buildGridModel([1], [entry(1, 1, 0, "DRAFT"), entry(2, 1, 1, "SUBMITTED"), entry(3, 1, 2, "LOCKED")]);
  assert.equal(isCellEditable(m.meta, 1, 0), true);
  assert.equal(isCellEditable(m.meta, 1, 1), false);
  assert.equal(isCellEditable(m.meta, 1, 2), false);
  assert.equal(isCellEditable(m.meta, 1, 7), true);                       // no entry yet
});

test("edit overlay: typing the original value back removes the edit", () => {
  const m = buildGridModel([1], [entry(1, 1, 0, "DRAFT", "10")]);
  let e = withEdit({}, m.rows, 1, 0, "received_from_grid_mw", "12");
  assert.equal(hasEdits(e), true);
  assert.equal(valueAt(m.rows, e, 1, 0, "received_from_grid_mw"), "12");
  e = withEdit(e, m.rows, 1, 0, "received_from_grid_mw", "10");
  assert.equal(hasEdits(e), false);
  e = withEdit({}, m.rows, 1, 5, "received_from_grid_mw", "");
  assert.equal(hasEdits(e), false);                                        // clearing an empty cell is not an edit
  e = withEdit({}, m.rows, 1, 5, "loadshed_mw", "0");
  assert.equal(hasEdits(e), true);                                         // zero is a real, saveable value
  assert.equal(hasEdits(revertEdit(e, 1, 5, "loadshed_mw")), false);
});

test("a numerically equal retype stays in the overlay (no snapping) but is not a real change", () => {
  const m = buildGridModel([1], [entry(1, 1, 0, "DRAFT", "13.000")]);
  const e = withEdit({}, m.rows, 1, 0, "received_from_grid_mw", "13");
  assert.equal(valueAt(m.rows, e, 1, 0, "received_from_grid_mw"), "13");
  assert.equal(buildBulkItems("2026-01-10", applyEdits(m.rows, e), m.rows).items.length, 0);
});

test("edit keys round-trip and reject junk", () => {
  assert.deepEqual(parseEditKey(editKey(7, 13, "demand_mw")), { feederId: 7, hour: 13, field: "demand_mw" });
  assert.equal(parseEditKey("7:13:voltage"), null);
  assert.equal(parseEditKey("nonsense"), null);
});

test("spreadsheet paste fills hours across and feeders down, skipping read-only cells and the grid edge", () => {
  const m = buildGridModel([1, 2], [entry(5, 1, 1, "APPROVED", "9")]);
  const r = pasteIntoEdits({}, m.rows, m.meta, { row: 0, hour: 0 }, "received_from_grid_mw", "1\t2\t3\n4\t5\t6\n7\t8\t9\n");
  // row 0 hour 1 is APPROVED (skipped); a third pasted line has no feeder (3 skipped)
  assert.equal(r.applied, 5);
  assert.equal(r.skipped, 4);
  assert.equal(valueAt(m.rows, r.edits, 1, 0, "received_from_grid_mw"), "1");
  assert.equal(valueAt(m.rows, r.edits, 1, 1, "received_from_grid_mw"), "9");   // untouched read-only value
  assert.equal(valueAt(m.rows, r.edits, 2, 2, "received_from_grid_mw"), "6");
  const edge = pasteIntoEdits({}, m.rows, m.meta, { row: 0, hour: 22 }, "loadshed_mw", "1\t2\t3\t4");
  assert.equal(edge.applied, 2);                                            // hours 22 and 23 only
  assert.equal(edge.skipped, 2);
  const crlf = pasteIntoEdits({}, m.rows, m.meta, { row: 1, hour: 0 }, "received_from_grid_mw", "5\r\n");
  assert.equal(crlf.applied, 1);
});

test("keyboard navigation clamps at the edges", () => {
  assert.deepEqual(moveCell({ row: 0, col: 0 }, "ArrowUp", 3, 24), { row: 0, col: 0 });
  assert.deepEqual(moveCell({ row: 0, col: 0 }, "ArrowDown", 3, 24), { row: 1, col: 0 });
  assert.deepEqual(moveCell({ row: 2, col: 23 }, "ArrowRight", 3, 24), { row: 2, col: 23 });
  assert.deepEqual(moveCell({ row: 1, col: 5 }, "Enter", 3, 24), { row: 2, col: 5 });
  assert.deepEqual(moveCell({ row: 1, col: 5 }, "ArrowLeft", 3, 24), { row: 1, col: 4 });
  assert.equal(moveCell({ row: 1, col: 5 }, "a", 3, 24), null);
});

const item = (feeder_id: number, entry_hour: number): BulkEntryItem => ({ feeder_id, entry_date: "2026-01-10", entry_hour, received_from_grid_mw: "1" });
const ok = (index: number, outcome: string) => ({ index, outcome, entry_id: index + 1, error: null });
const bad = (index: number, message: string) => ({ index, outcome: "rejected", entry_id: null, error: { code: "conflict", message } });

test("chunked save results are merged and rejections point at the right item", () => {
  const chunks = [[item(1, 0), item(1, 1)], [item(2, 0)]];
  const s = mergeBulk([{ results: [ok(0, "created"), bad(1, "Only DRAFT entries can be edited")] }, { results: [ok(0, "updated")] }], chunks);
  assert.deepEqual([s.created, s.updated, s.unchanged], [1, 1, 0]);
  assert.deepEqual(s.rejected, [{ item: item(1, 1), message: "Only DRAFT entries can be edited" }]);
  assert.deepEqual(mergeBulk([{ results: [{ index: 0, outcome: "rejected", entry_id: null, error: null }] }], [[item(3, 3)]]).rejected[0]?.message, "Rejected by the server");
});

test("after a save only the rejected cells keep their edits", () => {
  const base = buildGridModel([1, 2], []);
  let e = withEdit({}, base.rows, 1, 0, "received_from_grid_mw", "5");
  e = withEdit(e, base.rows, 1, 0, "loadshed_mw", "1");
  e = withEdit(e, base.rows, 2, 4, "received_from_grid_mw", "7");
  const kept = editsAfterSave(e, [{ item: item(1, 0) }]);
  assert.deepEqual(Object.keys(kept).sort(), [editKey(1, 0, "loadshed_mw"), editKey(1, 0, "received_from_grid_mw")].sort());
  assert.deepEqual(editsAfterSave(e, []), {});
});

test("submission plan separates ready, empty and already-submitted entries", () => {
  const plan = planSubmissions([
    entry(1, 1, 0, "DRAFT", "5", 3), entry(2, 1, 1, "DRAFT", null), entry(3, 1, 2, "SUBMITTED", "4"), entry(4, 2, 0, "APPROVED", "4"),
  ]);
  assert.deepEqual(plan.toSubmit, [{ id: 1, version: 3, feederId: 1, hour: 0 }]);
  assert.equal(plan.skippedEmpty, 1);
  assert.equal(plan.alreadySubmitted, 2);
});

test("a zero value counts as a value for submission", () => {
  const z: EntryLike = { ...entry(9, 1, 0, "DRAFT"), loadshed_mw: "0.000" };
  assert.equal(planSubmissions([z]).toSubmit.length, 1);
});

test("demand cannot be typed or pasted (DEM-1: derived by the server)", () => {
  const m = buildGridModel([1, 2], [{ ...entry(10, 1, 0, "DRAFT", "5"), demand_mw: "12.000", demand_source: "ENTERED" }]);
  assert.deepEqual(withEdit({}, m.rows, 1, 0, "demand_mw", "99"), {});                  // ignored, nothing to save
  const kept = withEdit({}, m.rows, 1, 0, "loadshed_mw", "1");
  assert.equal(withEdit(kept, m.rows, 1, 0, "demand_mw", "99"), kept);                  // other edits untouched
  const pasted = pasteIntoEdits({}, m.rows, m.meta, { row: 0, hour: 0 }, "demand_mw", "1\t2\n3\t4\n");
  assert.deepEqual(pasted, { edits: {}, applied: 0, skipped: 4 });
  assert.equal(valueAt(m.rows, {}, 1, 0, "demand_mw"), "12.000");                       // the stored value is shown
  assert.equal(m.meta.get(cellId(1, 0))?.demandEntered, true);
  const derived = buildGridModel([1], [{ ...entry(11, 1, 1, "DRAFT", "5"), demand_source: "DERIVED" }]);
  assert.equal(derived.meta.get(cellId(1, 1))?.demandEntered, false);
});

test("withoutField removes only that measure's edits and leaves the input untouched", () => {
  const edits = { "1:3:demand_mw": "9.5", "1:3:loadshed_mw": "0.2", "2:4:demand_mw": "7", "junk": "x" };
  const out = withoutField(edits, "demand_mw");
  assert.deepEqual(out, { "1:3:loadshed_mw": "0.2", "junk": "x" });
  assert.equal(Object.keys(edits).length, 4);
});

test("a default loss of zero alone does not make an entry submittable", () => {
  const onlyLoss: EntryLike = { ...entry(9, 1, 0, "DRAFT"), loss_mw: "0.000" };
  const plan = planSubmissions([onlyLoss]);
  assert.equal(plan.toSubmit.length, 0);
  assert.equal(plan.skippedEmpty, 1);
  assert.equal(buildGridModel([1], [onlyLoss]).meta.get("1:0")?.hasValue, false);
});

test("mergeBulk counts late writes only among written values, and a late rejected item is still a rejection", () => {
  const items = [1, 2, 3, 4].map((h) => ({ feeder_id: 1, entry_date: "2026-11-01", entry_hour: h, received_from_grid_mw: "1" }));
  const s = mergeBulk([{ results: [
    { index: 0, outcome: "created", entry_id: 1, error: null, late: true },
    { index: 1, outcome: "updated", entry_id: 2, error: null, late: true },
    { index: 2, outcome: "created", entry_id: 3, error: null, late: false },
    { index: 3, outcome: "rejected", entry_id: null, error: { code: "late_reason_required", message: "reason needed" }, late: true },
  ] }], [items]);
  assert.equal(s.created, 2); assert.equal(s.updated, 1); assert.equal(s.late, 2); assert.equal(s.unchanged, 0);
  assert.deepEqual(s.rejected.map((r) => r.message), ["reason needed"]);
  assert.equal(mergeBulk([{ results: [{ index: 0, outcome: "unchanged", entry_id: 1, error: null }] }], [items]).late, 0);   // field absent on older responses
});

test("Task 10: entries sit at their period's column and a 48-period day has 48 columns for edits and paste", () => {
  const half = { ...entry(1, 1, 0, "DRAFT", "2"), entry_hour: null, period_number: 42 };   // off the 00:00/60 grid: no hour label
  assert.equal(columnOf(half), 41);
  assert.equal(columnOf(entry(2, 1, 7)), 7);                                               // legacy fixture: the hour is the column
  const m = buildGridModel([1], [half], 48);
  assert.equal(m.columns, 48);
  assert.equal(Object.keys(m.rows[0]!.hours).length, 48);
  assert.equal(m.rows[0]!.hours[41]!.received_from_grid_mw, "2");
  assert.equal(buildGridModel([1], [half]).rows[0]!.hours[41], undefined);                // outside a 24-column day: not drawn
  const pasted = pasteIntoEdits({}, m.rows, m.meta, { row: 0, hour: 46 }, "received_from_grid_mw", "1\t2\t3");
  assert.deepEqual([pasted.applied, pasted.skipped], [0, 3]);                              // default 24 columns: all outside
  const wide = pasteIntoEdits({}, m.rows, m.meta, { row: 0, hour: 46 }, "received_from_grid_mw", "1\t2\t3", 48);
  assert.deepEqual([wide.applied, wide.skipped], [2, 1]);
});
