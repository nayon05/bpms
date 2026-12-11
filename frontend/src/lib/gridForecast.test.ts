import assert from "node:assert/strict";
import { test } from "node:test";
import type { AggMissingFeeder, AggSource, GridForecastHour } from "../api/types.ts";
import {
  contributions, excludedFeeders, feederCoverage, gridValueCaption, missingFeeders, parseGridForecastParams, withGridParam,
} from "./gridForecast.ts";

const P = (q: string) => new URLSearchParams(q);
const F = (code: string, pbs = "P"): AggMissingFeeder => ({ feeder_id: 1, feeder_code: code, pbs_id: 1, pbs_code: pbs, is_active: true });
const S = (code: string, mw: string, pbs = "P"): AggSource => ({
  forecast_id: 9, feeder_id: 1, feeder_code: code, grid_id: 1, pbs_id: 1, pbs_code: pbs, predicted_mw: mw, model_version_id: 5,
  horizon_hours: 1, forecast_origin: "2026-01-10T03:00:00Z", generated_at: "2026-01-09T18:00:00Z", data_quality_status: "OK",
});
const hour = (over: Partial<GridForecastHour>): GridForecastHour => ({
  hour_start_at: "2026-01-10T04:00:00Z", local_hour: 10, status: "COMPLETE", forecast_mw: "100.000",
  available_feeder_count: 3, total_feeder_count: 3, missing_feeders: [], sources: [], excluded_unassigned: [], breakdown: [],
  ...over,
});

test("URL state is read with defaults (lead time 1 h); there is no view parameter (hourly only)", () => {
  assert.deepEqual(parseGridForecastParams(P("grid=3&target=7&date=2026-01-10&horizon=24&view=daily")), {
    gridId: 3, targetId: 7, date: "2026-01-10", horizon: 24,
  });
  assert.deepEqual(parseGridForecastParams(P("")), { gridId: null, targetId: null, date: null, horizon: 1 });
});

test("URL values are never trusted", () => {
  assert.deepEqual(parseGridForecastParams(P("grid=-1&target=1.5&date=2026-02-30&horizon=25")), {
    gridId: null, targetId: null, date: null, horizon: 1,
  });
  assert.equal(parseGridForecastParams(P("horizon=0")).horizon, 1);
});

test("withGridParam sets and clears one key without touching the others", () => {
  const next = withGridParam(P("grid=3&date=2026-01-10"), "grid", null);
  assert.equal(next.toString(), "date=2026-01-10");
  assert.equal(withGridParam(next, "horizon", 6).get("horizon"), "6");
});

test("a partial value is never worded as a Grid total and a missing hour has no number", () => {
  assert.equal(gridValueCaption(hour({})), "Grid total");
  assert.equal(
    gridValueCaption(hour({ status: "PARTIAL", available_feeder_count: 2 })),
    "Partial: 2 of 3 feeders, not a Grid total",
  );
  assert.equal(gridValueCaption(hour({ status: "MISSING", forecast_mw: null, available_feeder_count: 0 })), "No forecast");
});

test("counts, missing feeders and feeder contributions are shown as sent", () => {
  const h = hour({
    status: "PARTIAL", available_feeder_count: 2, missing_feeders: [F("F-2"), F("F-9", "Q")],
    sources: [S("F-1", "40.125"), S("F-3", "9.000", "Q")],
  });
  assert.equal(feederCoverage(h), "2 of 3");
  assert.equal(missingFeeders(h), "F-2 (P), F-9 (Q)");  // each with the PBS it was assigned to in that hour
  assert.equal(contributions(h), "F-1 (P) 40.125, F-3 (Q) 9.000");
  assert.equal(missingFeeders(hour({})), "None");
  assert.equal(contributions(hour({})), "—");
});

test("GF-9a: forecasts of unassigned feeders are listed as excluded, never as contributions", () => {
  const h = hour({
    excluded_unassigned: [
      { forecast_id: 3, feeder_id: 7, feeder_code: "F-NEW", predicted_mw: "500.000", model_version_id: 8, reason: "NO_PBS_ASSIGNMENT" },
    ],
  });
  assert.equal(excludedFeeders(h), "F-NEW 500.000");
  assert.equal(contributions(h), "—");
  assert.equal(excludedFeeders(hour({})), "None");
});
