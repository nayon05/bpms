import assert from "node:assert/strict";
import { test } from "node:test";
import { LIMITS } from "../contract/generated.ts";
import { chartSummary, horizonOptions, modelEvaluationLink, parseDashboardParams, qualityExplanation, withHorizon, withPbs } from "./dashboard.ts";
import type { ChartPoint } from "./series.ts";

const P = (q: string) => new URLSearchParams(q);
const pt = (hour: number, over: Partial<ChartPoint> = {}): ChartPoint => ({
  t: Date.UTC(2026, 9, 27, hour), actual: null, forecast: null, band: null, actualStatus: null, horizon: null, forecastQuality: null, ...over,
});

test("horizon options come from the shared contract limit", () => {
  const o = horizonOptions();
  assert.equal(o[0], 1);
  assert.equal(o.length, LIMITS.maxHorizon);
  assert.equal(o[o.length - 1], LIMITS.maxHorizon);
});

test("valid URL state is read; defaults apply when absent", () => {
  assert.deepEqual(parseDashboardParams(P("pbs=5&horizon=24")), { pbsId: 5, horizon: 24 });
  assert.deepEqual(parseDashboardParams(P("")), { pbsId: null, horizon: "all" });
  assert.deepEqual(parseDashboardParams(P("horizon=all")), { pbsId: null, horizon: "all" });
});

test("URL values are never trusted: junk, zero, negatives, fractions and out-of-range fall back", () => {
  for (const q of ["pbs=abc", "pbs=0", "pbs=-3", "pbs=1.5", "pbs=", "pbs=5;drop"]) assert.equal(parseDashboardParams(P(q)).pbsId, null, q);
  for (const q of ["horizon=0", "horizon=-1", `horizon=${LIMITS.maxHorizon + 1}`, "horizon=2.5", "horizon=x", "horizon=1e1"]) assert.equal(parseDashboardParams(P(q)).horizon, "all", q);
  assert.equal(parseDashboardParams(P(`horizon=${LIMITS.maxHorizon}`)).horizon, LIMITS.maxHorizon);
});

test("switching PBS resets the horizon but keeps unrelated parameters; clearing the PBS removes it", () => {
  const next = withPbs(P("pbs=5&horizon=12&tab=x"), 7);
  assert.equal(next.get("pbs"), "7");
  assert.equal(next.has("horizon"), false);
  assert.equal(next.get("tab"), "x");
  assert.equal(withPbs(P("pbs=5"), null).has("pbs"), false);
});

test("choosing a horizon sets it, 'all' removes it, and the PBS is kept", () => {
  assert.equal(withHorizon(P("pbs=5"), 6).toString(), "pbs=5&horizon=6");
  assert.equal(withHorizon(P("pbs=5&horizon=6"), "all").toString(), "pbs=5");
});

test("inputs are not mutated", () => {
  const p = P("pbs=5&horizon=3");
  withPbs(p, 9); withHorizon(p, "all");
  assert.equal(p.toString(), "pbs=5&horizon=3");
});

test("evaluation deep link", () => {
  assert.equal(modelEvaluationLink(12, 5), "/forecasting/models?model=12&pbs=5");
  assert.equal(modelEvaluationLink(12, null), "/forecasting/models?model=12");
});

test("every stored quality status has an explanation, unknown ones say so, and no status gives nothing", () => {
  for (const s of ["OK", "DEGRADED_COMPLETENESS", "STALE_INPUT"]) assert.ok(qualityExplanation(s).length > 20, s);
  assert.equal(qualityExplanation("OK").includes("may be"), false);
  assert.match(qualityExplanation("STALE_INPUT"), /unreliable/);
  assert.match(qualityExplanation("DEGRADED_COMPLETENESS"), /less reliable/);
  assert.equal(qualityExplanation("SOMETHING_NEW"), "No explanation is available for this status.");
  assert.equal(qualityExplanation(null), "");
  assert.equal(qualityExplanation(undefined), "");
});

test("chart summary: empty window", () => {
  assert.equal(chartSummary([]), "There is nothing to plot in this window.");
});

test("chart summary: counts actuals, gaps and the forecast range; gaps are never described as zero", () => {
  const s = chartSummary([
    pt(0, { actual: 10, actualStatus: "COMPLETE" }),
    pt(1, { actual: null, actualStatus: "MISSING" }),
    pt(2, { actual: 12, actualStatus: "COMPLETE" }),
    pt(3, { forecast: 11.5, horizon: 1 }),
    pt(4, { forecast: 14.25, horizon: 2 }),
  ]);
  assert.match(s, /^5 time points from /);
  assert.match(s, /2 hours have an actual value; 1 hour has no actual value and appears as a gap\./);
  assert.match(s, /2 forecast values, between 11\.50 MW and 14\.25 MW\./);
  assert.ok(!/\b0 MW\b/.test(s));
});

test("chart summary: several gaps use the plural wording", () => {
  const s = chartSummary([pt(0, { actualStatus: "MISSING" }), pt(1, { actualStatus: "MISSING" }), pt(2, { actual: 4, actualStatus: "COMPLETE" })]);
  assert.match(s, /1 hour has an actual value; 2 hours have no actual value and appear as gaps\./);
});

test("chart summary: no gaps clause when there are none; forecast-only future hours are not gaps; no forecasts stated", () => {
  const noGaps = chartSummary([pt(0, { actual: 5, actualStatus: "COMPLETE" })]);
  assert.match(noGaps, /1 time point from/);
  assert.match(noGaps, /1 hour has an actual value\./);
  assert.ok(!/gap/.test(noGaps));
  assert.match(noGaps, /There are no forecast values in this window\./);
  const futureOnly = chartSummary([pt(5, { forecast: 3, horizon: 1 })]);
  assert.match(futureOnly, /0 hours have an actual value\./);
  assert.ok(!/gap/.test(futureOnly));
});
