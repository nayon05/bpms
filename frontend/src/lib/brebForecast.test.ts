import assert from "node:assert/strict";
import { test } from "node:test";
import { parseBrebForecastParams, withBrebParam } from "./brebForecast.ts";

const P = (q: string) => new URLSearchParams(q);

test("URL state is read with defaults (lead time 1 h) and never trusted", () => {
  assert.deepEqual(parseBrebForecastParams(P("target=7&date=2026-01-10&horizon=24")), { targetId: 7, date: "2026-01-10", horizon: 24 });
  assert.deepEqual(parseBrebForecastParams(P("")), { targetId: null, date: null, horizon: 1 });
  assert.deepEqual(parseBrebForecastParams(P("target=-1&date=2026-02-30&horizon=25")), { targetId: null, date: null, horizon: 1 });
});

test("withBrebParam sets and clears one key", () => {
  assert.equal(withBrebParam(P("target=1&horizon=2"), "horizon", null).toString(), "target=1");
  assert.equal(withBrebParam(P("target=1"), "date", "2026-01-10").get("date"), "2026-01-10");
});
