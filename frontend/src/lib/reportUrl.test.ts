import assert from "node:assert/strict";
import { test } from "node:test";
import { defaultReportState, hasHourWindow, hourQuery, readReportState, writeReportState } from "./reportUrl.ts";

const defaults = defaultReportState({ from: "2026-01-04", to: "2026-01-10" });

test("an empty URL gives the defaults", () => {
  assert.deepEqual(readReportState(new URLSearchParams(), defaults), defaults);
});

test("every filter round-trips through the URL and unrelated keys (paging) are kept", () => {
  const state = {
    ...defaults, tab: "missing" as const, range: { from: "2026-02-01", to: "2026-02-03" }, statuses: ["APPROVED", "LOCKED"],
    entity: "grids" as const, grain: "HOURLY" as const, touGrain: "HOUR_OF_DAY" as const, groupBy: "zone" as const,
    place: { zoneId: 1, pbsId: 7, gridId: 3, feederId: 40 }, hours: { from: 22, to: 2 },
  };
  const url = writeReportState(new URLSearchParams("limit=50"), state, defaults);
  assert.equal(url.get("limit"), "50");
  assert.deepEqual(readReportState(url, defaults), state);
});

test("defaults are left out of the URL", () => {
  const url = writeReportState(new URLSearchParams("tab=tou&zone=4&hour_from=3&hour_to=3"), defaults, defaults);
  assert.equal(url.toString(), "from=2026-01-04&to=2026-01-10");
});

test("junk values fall back to the defaults", () => {
  const url = new URLSearchParams("tab=admin&entity=users&grain=YEARLY&tou_grain=x&group_by=feeder&from=yesterday&to=2026-01-10&status=BOGUS&status=APPROVED&status=APPROVED&hour_from=24");
  const s = readReportState(url, defaults);
  assert.deepEqual({ ...s, statuses: [] }, defaults);
  assert.deepEqual(s.statuses, ["APPROVED"]);
});

test("an Up to hour never stands alone, and a lone Hour selects that hour", () => {
  assert.deepEqual(readReportState(new URLSearchParams("hour_to=5"), defaults).hours, { from: null, to: null });
  assert.deepEqual(readReportState(new URLSearchParams("hour_from=5"), defaults).hours, { from: 5, to: 5 });
  assert.deepEqual(hourQuery({ from: null, to: 3 }), { hour_from: null, hour_to: null });
  assert.deepEqual(hourQuery({ from: 8, to: 9 }), { hour_from: 8, hour_to: 9 });
  assert.equal(hasHourWindow({ from: 0, to: 0 }), true);
  assert.equal(hasHourWindow({ from: null, to: null }), false);
});

test("the feeder level and the whole-period detail survive the URL", () => {
  const s = readReportState(new URLSearchParams("entity=feeders&grain=PERIOD"), defaults);
  assert.equal(s.entity, "feeders");
  assert.equal(s.grain, "PERIOD");
});

test("REP-2 R-7: the Late entries tab round-trips through the address", () => {
  const d = defaultReportState({ from: "2026-01-01", to: "2026-01-07" });
  const written = writeReportState(new URLSearchParams(), { ...d, tab: "late" }, d);
  assert.equal(written.get("tab"), "late");
  assert.equal(readReportState(written, d).tab, "late");
});
