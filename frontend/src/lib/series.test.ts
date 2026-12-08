import assert from "node:assert/strict";
import { test } from "node:test";
import { forecastFreshness, hasBand, intervalLabel, intervalLegend, mergeActualsAndForecast, toBand, valueExtent, windowAroundOrigin } from "./series.ts";

const a = (ts: string, v: number | null, status = "COMPLETE") => ({ ts, value_mw: v, status });
const f = (ts: string, h: number, v: string, q = "OK") => ({ horizon_hours: h, target_ts: ts, predicted_mw: v, data_quality_status: q });

test("merges onto one sorted axis; gaps stay null and are never filled", () => {
  const m = mergeActualsAndForecast(
    [a("2026-01-10T02:00:00Z", 12), a("2026-01-10T00:00:00Z", 10), a("2026-01-10T01:00:00Z", null, "MISSING")],
    [f("2026-01-10T03:00:00Z", 1, "13.250"), f("2026-01-10T02:00:00Z", 24, "11.5")],
  );
  assert.deepEqual(m.map((p) => p.t), [...m.map((p) => p.t)].sort((x, y) => x - y));
  assert.equal(m.length, 4);
  assert.equal(m[1]?.actual, null);                          // the missing hour is a real gap
  assert.equal(m[1]?.actualStatus, "MISSING");
  assert.equal(m[2]?.actual, 12);
  assert.equal(m[2]?.forecast, 11.5);                        // overlap: same instant carries both series
  assert.equal(m[3]?.forecast, 13.25);
  assert.equal(m[3]?.actual, null);
});

test("invalid timestamps and non-numeric values are dropped safely", () => {
  const m = mergeActualsAndForecast([a("not-a-date", 1)], [f("2026-01-10T00:00:00Z", 1, "NaN")]);
  assert.equal(m.length, 1);
  assert.equal(m[0]?.forecast, null);
  assert.deepEqual(mergeActualsAndForecast([], []), []);
});

test("window around the forecast origin and value extent", () => {
  const pts = mergeActualsAndForecast(
    [a("2026-01-10T00:00:00Z", 5), a("2026-01-10T10:00:00Z", 20)], [f("2026-01-10T12:00:00Z", 2, "7")]);
  const w = windowAroundOrigin(pts, "2026-01-10T10:00:00Z", 3);
  assert.equal(w.length, 2);
  assert.deepEqual(valueExtent(pts), [5, 20]);
  assert.equal(valueExtent([]), null);
  assert.equal(windowAroundOrigin(pts, null, 3).length, 3);
});

test("freshness labels never claim freshness without evidence", () => {
  assert.equal(forecastFreshness(false, "OK").level, "fresh");
  assert.equal(forecastFreshness(true, "OK").level, "stale");
  assert.equal(forecastFreshness(null, "OK").level, "unknown");
  assert.equal(forecastFreshness(false, "NO_ACTIVE_MODEL").label, "No active model");
  assert.equal(forecastFreshness(false, "NO_FORECAST_YET").level, "unknown");
});

// ---- prediction intervals: only a complete, ordered pair from the server is ever drawn or shown ----

test("toBand accepts a complete ordered pair (numbers or decimal strings) and nothing else", () => {
  assert.deepEqual(toBand("92.500", "107.500"), [92.5, 107.5]);
  assert.deepEqual(toBand(0, 10), [0, 10]);
  assert.deepEqual(toBand(5, 5), [5, 5]);                       // a degenerate band is still a valid pair
  for (const [lo, up] of [[null, 10], [10, null], [undefined, undefined], [110, 90], ["x", 5], [5, "NaN"], [Infinity, 9], [1, Infinity]] as const) {
    assert.equal(toBand(lo, up), null, `${String(lo)} / ${String(up)}`);
  }
});

test("a null bound is 'no interval', never zero (a lower bound of 0 is real, a missing one is not)", () => {
  assert.deepEqual(toBand(0, 4), [0, 4]);
  assert.equal(toBand(null, 4), null);
});

test("intervalLabel shows the range or 'Not available', never a made-up number", () => {
  assert.equal(intervalLabel({ lower_mw: "92.5", upper_mw: "107.5" }), "92.50 to 107.50");
  assert.equal(intervalLabel({ lower_mw: 1, upper_mw: 2 }, 0), "1 to 2");
  assert.equal(intervalLabel({ lower_mw: null, upper_mw: null }), "Not available");
  assert.equal(intervalLabel({}), "Not available");
  assert.equal(intervalLabel({ lower_mw: "9", upper_mw: "1" }), "Not available");
});

test("intervalLegend names the level, and falls back for a missing or implausible one", () => {
  assert.equal(intervalLegend("0.800"), "80% interval");
  assert.equal(intervalLegend(0.9), "90% interval");
  assert.equal(intervalLegend(0.5), "50% interval");
  for (const bad of [null, undefined, "", "abc", 0.49, 1, 1.5, -0.8]) assert.equal(intervalLegend(bad as never), "Interval", String(bad));
});

test("merging carries the band onto the forecast point only, and the value range includes it", () => {
  const withBand = { ...f("2026-10-27T12:00:00+06:00", 1, "100.000"), lower_mw: "90.000", upper_mw: "112.000" };
  const without = f("2026-10-27T13:00:00+06:00", 2, "101.000");
  const pts = mergeActualsAndForecast([a("2026-10-27T11:00:00+06:00", 98)], [withBand, without]);
  assert.deepEqual(pts.map((p) => p.band), [null, [90, 112], null]);
  assert.equal(hasBand(pts), true);
  assert.equal(hasBand(mergeActualsAndForecast([a("2026-10-27T11:00:00+06:00", 98)], [without])), false);
  assert.deepEqual(valueExtent(pts), [90, 112]);                                  // the band widens the axis so it is never clipped
});

test("an inverted band from the server is dropped, so the chart can never draw a negative-height area", () => {
  const bad = { ...f("2026-10-27T12:00:00+06:00", 1, "100.000"), lower_mw: "120", upper_mw: "80" };
  const [p] = mergeActualsAndForecast([], [bad]);
  assert.equal(p?.band, null);
  assert.equal(p?.forecast, 100);                                                 // the point forecast itself is unaffected
});

