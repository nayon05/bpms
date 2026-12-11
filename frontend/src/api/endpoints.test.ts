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
  await api.entries.summary({ zone_id: 2, on: "2026-11-01", hour_from: 11 });
  const sig = calls.map((c) => `${c.method} ${c.path}`);
  assert.deepEqual(sig, [
    "GET /forecasting/pbs/7", "GET /forecasting/pbs/7/actuals", "POST /forecasting/models/9/promote",
    "POST /forecasting/models/9/rollback", "POST /forecasting/training-runs", "PUT /entries/bulk",
    "POST /entries/4/transitions", "POST /network-assignments/reassign", "GET /reports/completeness",
    "GET /entries/summary",
  ]);
  assert.deepEqual(calls[0]?.opts, { query: { horizon: 6 } });
  assert.deepEqual(calls[5]?.opts?.body, { items: [{ feeder_id: 1, entry_date: "2026-01-10", entry_hour: 0, received_from_grid_mw: "5" }] });
  assert.equal(calls[3]?.opts?.body, undefined);                                   // rollback has no body
  assert.deepEqual(calls[8]?.opts?.query?.["status"], ["APPROVED", "LOCKED"]);
  assert.deepEqual(calls[9]?.opts, { query: { zone_id: 2, on: "2026-11-01", hour_from: 11 } });
});

test("the help manual is requested without any parameter (the server picks it from the account)", async () => {
  const { http, calls } = fakeHttp();
  await createApi(http).help.manual();
  assert.deepEqual(calls, [{ method: "GET", path: "/help/manual", opts: {} }]);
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

test("login and logout are cookie calls that never carry a token; logout always clears the local session", async () => {
  const t: TokenResponse = { access_token: "a", token_type: "bearer", expires_in: 900 };
  const h = fakeHttp(t);
  await createApi(h.http).auth.login("a@example.test", "secret password");
  assert.deepEqual(h.session(), t);
  assert.equal(h.calls[0]?.opts?.auth, false);
  assert.equal(h.calls[0]?.opts?.cookie, true);
  const out = fakeHttp();
  out.failNext();
  await assert.rejects(createApi(out.http).auth.logout());                          // server error surfaces...
  assert.equal(out.cleared(), 1);                                                    // ...but the local token is gone regardless
  assert.deepEqual(out.calls[0]?.opts, { auth: false, cookie: true });               // no body: the cookie identifies the session
});

test("session lookups and password changes use the cookie, never a token in the body", async () => {
  const { http, calls } = fakeHttp({ id: "s1" });
  const api = createApi(http);
  await api.auth.currentSessionId();
  await api.auth.revokeOtherSessions();
  await api.auth.changePassword("old pass", "new pass");
  assert.deepEqual(calls.map((c) => `${c.method} ${c.path} ${c.opts?.cookie}`),
    ["POST /auth/sessions/current true", "POST /auth/sessions/revoke-others true", "POST /auth/change-password true"]);
  assert.equal(calls[0]?.opts?.body, undefined);
  assert.equal(calls[1]?.opts?.body, undefined);
});

test("TOU administration: paths, methods and bodies; the cancel reason travels as a query parameter", async () => {
  const { http, calls } = fakeHttp();
  const api = createApi(http);
  const band = { day_type: "NORMAL", category: "PEAK", start_minute: 0, duration_minutes: 1440 };
  await api.schedules.tou.list({ limit: 200 });
  await api.schedules.tou.create({ schedule_key: "TARIFF-2027" });
  await api.schedules.tou.createVersion(3, { bands: [band] });
  await api.schedules.tou.version(4);
  await api.schedules.tou.replaceBands(4, [band]);
  await api.schedules.tou.validate(4);
  await api.schedules.tou.activate(4);
  await api.schedules.tou.retire(4);
  await api.schedules.tou.holidays.list({ year: 2026 });
  await api.schedules.tou.holidays.revisions();
  await api.schedules.tou.holidays.add({ holiday_date: "2026-12-16", name: "Victory Day", reason: null });
  await api.schedules.tou.holidays.revoke(8, "Entered twice");
  await api.schedules.tou.assignments.list({ pbs_id: 7 });
  await api.schedules.tou.assignments.history({ pbs_id: 7 });
  await api.schedules.tou.assignments.create({ pbs_id: 7, tou_schedule_version_id: 4, effective_from: "2027-01-01" });
  await api.schedules.tou.assignments.change({ pbs_id: 7, tou_schedule_version_id: 5, effective_from: "2027-02-01", reason: "New tariff" });
  await api.schedules.tou.assignments.assignMissing({ tou_schedule_version_id: 4, effective_from: "2027-01-01" });
  await api.schedules.tou.assignments.remove(9, "Wrong date");
  assert.deepEqual(calls.map((c) => `${c.method} ${c.path}`), [
    "GET /tou-schedules", "POST /tou-schedules", "POST /tou-schedules/3/versions", "GET /tou-schedule-versions/4", "PUT /tou-schedule-versions/4/bands",
    "POST /tou-schedule-versions/4/validate", "POST /tou-schedule-versions/4/activate", "POST /tou-schedule-versions/4/retire",
    "GET /tou-holidays", "GET /tou-holidays/revisions", "POST /tou-holidays", "POST /tou-holidays/8/revoke",
    "GET /pbs-tou-assignments", "GET /pbs-tou-assignments/history", "POST /pbs-tou-assignments", "POST /pbs-tou-assignments/change",
    "POST /pbs-tou-assignments/assign-missing", "DELETE /pbs-tou-assignments/9",
  ]);
  assert.deepEqual(calls[4]?.opts?.body, { bands: [band] });
  assert.deepEqual(calls[11]?.opts?.body, { reason: "Entered twice" });
  assert.deepEqual(calls[17]?.opts, { query: { reason: "Wrong date" } });
  assert.equal((calls[17]?.opts as { body?: unknown } | undefined)?.body, undefined);
});
