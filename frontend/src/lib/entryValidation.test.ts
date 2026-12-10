import assert from "node:assert/strict";
import { test } from "node:test";
import {
  buildBulkItems, demandSourceLabel, emptyCell, isFutureDate, isWritableField, MEASUREMENT_FIELDS, validateHour, validateMw, WRITABLE_FIELDS,
  type FeederRow,
} from "./entryValidation.ts";

test("MW validation mirrors NUMERIC(12,3) non-negative", () => {
  for (const ok of ["12", "12.5", "12.345", "0", "0.001", " 7 "]) assert.equal(validateMw(ok).ok, true, ok);
  assert.deepEqual(validateMw(""), { ok: true, value: null });
  for (const bad of ["-1", "1e3", "12.3456", "1,5", "abc", ".5", "5.", "Infinity", "NaN", "1 000", "1000000000"]) {
    assert.equal(validateMw(bad).ok, false, bad);
  }
  assert.equal(validateMw("999999999.999").ok, true);
});

test("hour validation", () => {
  assert.equal(validateHour(0) && validateHour(23), true);
  assert.equal(validateHour(24) || validateHour(-1) || validateHour(1.5), false);
});

test("future dates are judged in the business timezone", () => {
  const now = new Date("2026-03-31T20:30:00Z");               // 1 April in Dhaka
  assert.equal(isFutureDate("2026-04-01", "Asia/Dhaka", now), false);
  assert.equal(isFutureDate("2026-04-02", "Asia/Dhaka", now), true);
});

const cell = (received: string, extra: Partial<Record<string, string>> = {}) => ({ ...emptyCell(), received_from_grid_mw: received, ...extra });
const row = (feederId: number, hours: Record<number, ReturnType<typeof cell>>): FeederRow => ({ feederId, hours });

test("only changed cells are sent, and only their changed fields", () => {
  const original = [row(1, { 0: cell("10"), 1: cell("11", { loadshed_mw: "2" }) })];
  const edited = [row(1, { 0: cell("10"), 1: cell("11", { loadshed_mw: "3" }), 2: cell("12") })];
  const { items, errors } = buildBulkItems("2026-01-10", edited, original);
  assert.deepEqual(errors, []);
  assert.deepEqual(items, [
    { feeder_id: 1, entry_date: "2026-01-10", entry_hour: 1, loadshed_mw: "3" },       // untouched fields are not overwritten
    { feeder_id: 1, entry_date: "2026-01-10", entry_hour: 2, received_from_grid_mw: "12" },
  ]);
});

test("clearing a previously entered value sends null; clearing an empty cell sends nothing", () => {
  const original = [row(1, { 0: cell("10") })];
  const edited = [row(1, { 0: cell(""), 5: cell("") })];
  const { items } = buildBulkItems("2026-01-10", edited, original);
  assert.deepEqual(items, [{ feeder_id: 1, entry_date: "2026-01-10", entry_hour: 0, received_from_grid_mw: null }]);
});

test("invalid cells are reported with their position and not sent", () => {
  const { items, errors } = buildBulkItems("2026-01-10", [row(3, { 4: cell("-5"), 5: cell("6") })], []);
  assert.equal(items.length, 1);
  assert.equal(items[0]?.entry_hour, 5);
  assert.deepEqual(errors.map((e) => [e.feederId, e.hour, e.field]), [[3, 4, "received_from_grid_mw"]]);
});

test("demand is never sent (DEM-1: the server derives it), even if a cell somehow holds one", () => {
  const edited = [row(1, { 0: cell("", { demand_mw: "50" }), 1: cell("7", { demand_mw: "50" }) })];
  const { items, errors } = buildBulkItems("2026-01-10", edited, []);
  assert.deepEqual(errors, []);
  assert.deepEqual(items, [{ feeder_id: 1, entry_date: "2026-01-10", entry_hour: 1, received_from_grid_mw: "7" }]);
  assert.equal(items.some((i) => "demand_mw" in i), false);
});

test("only the four components are writable; demand is the derived field", () => {
  assert.deepEqual([...WRITABLE_FIELDS], ["received_from_grid_mw", "local_generation_mw", "loadshed_mw", "loss_mw"]);
  assert.equal(isWritableField("demand_mw"), false);
  assert.equal(isWritableField("loss_mw"), true);
  assert.deepEqual([...MEASUREMENT_FIELDS], ["received_from_grid_mw", "local_generation_mw", "loadshed_mw"]);
  assert.equal(demandSourceLabel("ENTERED"), "entered");
  assert.equal(demandSourceLabel("DERIVED"), "calculated");
  assert.equal(demandSourceLabel(undefined), null);
});
