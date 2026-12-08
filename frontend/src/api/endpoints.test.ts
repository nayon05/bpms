import assert from "node:assert/strict";
import { test } from "node:test";
import { createApi } from "./endpoints.ts";
import type { Http, RequestOptions } from "./http.ts";
import type { TokenResponse } from "./types.ts";

interface Rec { method: string; path: string; opts: RequestOptions | undefined }

function fakeHttp(reply: unknown = {}) {
  const calls: Rec[] = [];
  let session: TokenResponse | null = null;
  let cleared = 0;
  let fail = false;
  const http: Http = {
    request: async <T,>(method: string, path: string, opts?: RequestOptions) => {
      calls.push({ method, path, opts });
      if (fail) throw new Error("boom");
      return reply as T;
    },
    download: async () => ({ blob: new Blob([]), filename: null }),
    setSession: (t) => { session = t; },
    clearSession: () => { cleared++; },
  };
  return { http, calls, session: () => session, cleared: () => cleared, failNext: () => { fail = true; } };
}

test("paths, methods, queries and bodies match the backend contract", async () => {
  const { http, calls } = fakeHttp();
  const api = createApi(http);
  await api.forecasting.pbsForecast(7, { horizon: 6 });
  await api.forecasting.actuals(7, { target_definition_id: 3, date_from: "2026-01-10", date_to: "2026-01-11" });
  await api.forecasting.models.promote(9, { min_relative_wape_improvement_pct: 5, max_abs_bias_pct: 3, min_folds: 4, min_test_rows: 500, required_horizons: [1, 24] });
  await api.forecasting.models.rollback(9);
  await api.forecasting.trainingRuns.request({ target_definition_id: 3, pbs_id: 7 });
  await api.entries.bulk([{ feeder_id: 1, entry_date: "2026-01-10", entry_hour: 0, received_from_grid_mw: "5" }]);
  await api.entries.transition(4, { action: "APPROVE", version: 2 });
  await api.assignments.reassign({ feeder_id: 1, pbs_id: 2, effective_from: "2026-02-01", reason: "reconfiguration" });
  await api.reports.completeness({ date_from: "2026-01-01", date_to: "2026-01-31", group_by: "zone", status: ["APPROVED", "LOCKED"] });
  const sig = calls.map((c) => `${c.method} ${c.path}`);
  assert.deepEqual(sig, [
    "GET /forecasting/pbs/7", "GET /forecasting/pbs/7/actuals", "POST /forecasting/models/9/promote",
    "POST /forecasting/models/9/rollback", "POST /forecasting/training-runs", "PUT /entries/bulk",
    "POST /entries/4/transitions", "POST /network-assignments/reassign", "GET /reports/completeness",
  ]);
  assert.deepEqual(calls[0]?.opts, { query: { horizon: 6 } });
  assert.deepEqual(calls[5]?.opts?.body, { items: [{ feeder_id: 1, entry_date: "2026-01-10", entry_hour: 0, received_from_grid_mw: "5" }] });
  assert.equal(calls[3]?.opts?.body, undefined);                                   // rollback has no body
  assert.deepEqual(calls[8]?.opts?.query?.["status"], ["APPROVED", "LOCKED"]);
});

test("crud helpers use REST conventions", async () => {
  const { http, calls } = fakeHttp();
  const api = createApi(http);
  await api.zones.list({ limit: 10 });
  await api.zones.create({ code: "Z1", name: "North" });
  await api.zones.update(3, { name: "North Zone" });
  await api.zones.remove(3);
  assert.deepEqual(calls.map((c) => `${c.method} ${c.path}`), ["GET /zones", "POST /zones", "PATCH /zones/3", "DELETE /zones/3"]);
});

test("login stores the session without sending a token; logout always clears it", async () => {
  const t: TokenResponse = { access_token: "a", refresh_token: "r", token_type: "bearer", expires_in: 900 };
  const h = fakeHttp(t);
  await createApi(h.http).auth.login("a@example.test", "secret password");
  assert.deepEqual(h.session(), t);
  assert.equal(h.calls[0]?.opts?.auth, false);
  const out = fakeHttp();
  out.failNext();
  await assert.rejects(createApi(out.http).auth.logout("r"));                       // server error surfaces...
  assert.equal(out.cleared(), 1);                                                    // ...but local tokens are gone regardless
  const none = fakeHttp();
  await createApi(none.http).auth.logout(null);
  assert.equal(none.calls.length, 0);
  assert.equal(none.cleared(), 1);
});
