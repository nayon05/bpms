import assert from "node:assert/strict";
import { test } from "node:test";
import type { ZoneForecastHour } from "../api/types.ts";
import { hourLabel, missingList, parseZoneForecastParams, pbsCoverage, valueCaption, withParam } from "./zoneForecast.ts";

const P = (q: string) => new URLSearchParams(q);
const hour = (over: Partial<ZoneForecastHour>): ZoneForecastHour => ({
  hour_start_at: "2026-01-10T04:00:00Z", local_hour: 10, status: "COMPLETE", forecast_mw: "250.000",
  available_pbs_count: 3, total_pbs_count: 3, missing_pbs: [], sources: [], ...over,
});

test("URL state is read, with defaults: lead time 1 h, hourly view", () => {
  assert.deepEqual(parseZoneForecastParams(P("zone=3&target=7&date=2026-01-10&horizon=24&view=daily")), {
    zoneId: 3, targetId: 7, date: "2026-01-10", horizon: 24, view: "daily",
  });
  assert.deepEqual(parseZoneForecastParams(P("")), { zoneId: null, targetId: null, date: null, horizon: 1, view: "hourly" });
});

test("URL values are never trusted", () => {
  const junk = parseZoneForecastParams(P("zone=-1&target=1.5&date=2026-02-30&horizon=25&view=weekly"));
  assert.deepEqual(junk, { zoneId: null, targetId: null, date: null, horizon: 1, view: "hourly" });
  assert.equal(parseZoneForecastParams(P("horizon=0")).horizon, 1);
  assert.equal(parseZoneForecastParams(P("zone=abc")).zoneId, null);
});

test("withParam sets and clears one key without touching the others", () => {
  assert.equal(withParam(P("zone=1&horizon=2"), "horizon", 5).toString(), "zone=1&horizon=5");
  assert.equal(withParam(P("zone=1&horizon=2"), "zone", null).toString(), "horizon=2");
});

test("a PARTIAL value is never worded as a Zone total; MISSING has no number", () => {
  assert.equal(valueCaption(hour({})), "Zone total");
  const partial = hour({ status: "PARTIAL", forecast_mw: "250.000", available_pbs_count: 2, missing_pbs: [{ id: 3, code: "PBS-3", name: "x", is_active: true }] });
  assert.equal(valueCaption(partial), "Partial: 2 of 3 PBS, not a Zone total");
  assert.equal(missingList(partial), "PBS-3");
  assert.equal(pbsCoverage(partial), "2 of 3");
  assert.equal(valueCaption(hour({ status: "MISSING", forecast_mw: null, available_pbs_count: 0 })), "No forecast");
  assert.equal(missingList(hour({})), "None");
});

test("hour labels are hour-beginning clock hours", () => {
  assert.equal(hourLabel(0), "00:00–01:00");
  assert.equal(hourLabel(23), "23:00–00:00");
});
