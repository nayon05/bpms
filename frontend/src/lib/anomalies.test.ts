import assert from "node:assert/strict";
import { test } from "node:test";
import type { Anomaly } from "../api/types.ts";
import {
  anomalyQuery, buildReview, canReviewAnomaly, DEFAULT_FILTERS, describeAnomaly, filterProblem, measureLabel,
  NOTE_MAX, readFilters, reviewErrorMessage, ruleLabel, statusTone, writeFilter,
} from "./anomalies.ts";
import { PERM } from "./permissions.ts";
import { makeUser } from "./testing.ts";

const spike = (over: Partial<Anomaly> = {}): Anomaly => ({
  id: 1, pbs_id: 5, feeder_id: 9, measure: "received_from_grid_mw", rule: "SPIKE", ts_start: "2026-03-14T05:00:00+06:00",
  ts_end: "2026-03-14T05:00:00+06:00", observed: "400.000", expected: "50.000", score: "33.300", detector_version: "robust-mad-1",
  parameters: {}, detail: { direction: "high" }, status: "OPEN", reviewed_by: null, reviewed_at: null, review_note: null,
  created_at: "2026-03-15T00:00:00Z", ...over,
});
const params = (s: string) => new URLSearchParams(s);

test("labels: known values are readable, unknown ones are shown exactly as received", () => {
  assert.equal(measureLabel("loadshed_mw"), "Load-shedding");
  assert.equal(measureLabel("demand_mw"), "Demand (older flags only)");   // no longer scanned; stored flags stay readable
  assert.equal(measureLabel("loss_mw"), "Loss");                          // scanned since 2026-12-10
  assert.equal(measureLabel("mystery_mw"), "mystery_mw");
  assert.equal(ruleLabel("SPIKE"), "Unusual value");
  assert.equal(ruleLabel("FLAT_RUN"), "Repeated value");
  assert.equal(ruleLabel("NEW_RULE"), "NEW_RULE");
});

test("a spike is described as unusual, with direction and the usual value, never as an error", () => {
  const text = describeAnomaly(spike());
  assert.match(text, /Received from grid was 400\.000 MW, higher than usual/);
  assert.match(text, /typically about 50\.000 MW/);
  assert.doesNotMatch(text, /error|wrong|fault/i);
  assert.match(describeAnomaly(spike({ detail: { direction: "low" } })), /lower than usual/);
  assert.match(describeAnomaly(spike({ detail: {} })), /different than usual/);
});

test("a missing expected value is a dash, never zero", () => {
  const text = describeAnomaly(spike({ expected: null }));
  assert.match(text, /about \u2014\)/);
  assert.doesNotMatch(text, /0\.000 MW\)/);
});

test("a repeated value says how long it stayed the same", () => {
  const a = spike({ rule: "FLAT_RUN", observed: "42.000", expected: null, score: "30.000", detail: { hours: 30 } });
  assert.equal(describeAnomaly(a), "Received from grid stayed at 42.000 MW 30 hours in a row.");
  assert.match(describeAnomaly({ ...a, detail: {}, score: "26.000" }), /26 hours in a row/);
  assert.match(describeAnomaly({ ...a, detail: {}, score: "junk" }), /for a long time/);
});

test("status tones: open needs attention, confirmed is serious, anything else is neutral", () => {
  assert.equal(statusTone("OPEN"), "warn");
  assert.equal(statusTone("CONFIRMED"), "bad");
  assert.equal(statusTone("DISMISSED"), "neutral");
  assert.equal(statusTone("???"), "neutral");
});

test("filters: defaults start from OPEN flags; valid URL values are read", () => {
  assert.deepEqual(readFilters(params("")), DEFAULT_FILTERS);
  const f = readFilters(params("status=CONFIRMED&rule=FLAT_RUN&measure=loadshed_mw&pbs=7&date_from=2026-03-01&date_to=2026-03-31"));
  assert.deepEqual(f, { status: "CONFIRMED", rule: "FLAT_RUN", measure: "loadshed_mw", pbsId: 7, dateFrom: "2026-03-01", dateTo: "2026-03-31" });
  assert.equal(readFilters(params("status=ALL")).status, "ALL");
});

test("filters: junk in the URL is never trusted", () => {
  const f = readFilters(params("status=BOGUS&rule=x&measure=y&pbs=-3&date_from=2026-13-40&date_to=soon"));
  assert.deepEqual(f, DEFAULT_FILTERS);
  assert.equal(readFilters(params("pbs=0")).pbsId, null);
  assert.equal(readFilters(params("pbs=1.5")).pbsId, null);
});

test("writing a filter omits defaults, keeps the others and restarts paging", () => {
  let p = writeFilter(params("offset=50&rule=SPIKE"), "status", "ALL");
  assert.equal(p.get("status"), "ALL");
  assert.equal(p.get("offset"), null);
  assert.equal(p.get("rule"), "SPIKE");
  p = writeFilter(p, "status", "OPEN");
  assert.equal(p.get("status"), null);
  p = writeFilter(p, "rule", "");
  assert.equal(p.get("rule"), null);
  assert.equal(writeFilter(params(""), "pbsId", "12").get("pbs"), "12");
  assert.equal(writeFilter(params(""), "dateFrom", "2026-03-01").get("date_from"), "2026-03-01");
});

test("writing does not mutate its input", () => {
  const original = params("rule=SPIKE");
  writeFilter(original, "rule", "FLAT_RUN");
  assert.equal(original.get("rule"), "SPIKE");
});

test("the query sends only what is chosen, and 'all statuses' sends no status", () => {
  assert.deepEqual(anomalyQuery(DEFAULT_FILTERS), { status: "OPEN" });
  assert.deepEqual(anomalyQuery({ ...DEFAULT_FILTERS, status: "ALL" }), {});
  assert.deepEqual(
    anomalyQuery({ status: "DISMISSED", rule: "SPIKE", measure: "demand_mw", pbsId: 3, dateFrom: "2026-03-01", dateTo: "2026-03-02" }),
    { status: "DISMISSED", rule: "SPIKE", measure: "demand_mw", pbs_id: 3, date_from: "2026-03-01", date_to: "2026-03-02" });
});

test("a reversed date range is a problem; open-ended ranges are fine", () => {
  assert.match(filterProblem({ ...DEFAULT_FILTERS, dateFrom: "2026-03-05", dateTo: "2026-03-01" }) ?? "", /must not be before/);
  assert.equal(filterProblem({ ...DEFAULT_FILTERS, dateFrom: "2026-03-05" }), null);
  assert.equal(filterProblem({ ...DEFAULT_FILTERS, dateFrom: "2026-03-05", dateTo: "2026-03-05" }), null);
});

test("review is offered only for OPEN flags and only with anomalies:review", () => {
  const admin = makeUser("PBS_ADMIN", 5, 2);
  assert.equal(canReviewAnomaly(admin, spike()), true);
  assert.equal(canReviewAnomaly(admin, spike({ status: "DISMISSED" })), false);
  assert.equal(canReviewAnomaly(admin, spike({ status: "CONFIRMED" })), false);
  assert.equal(canReviewAnomaly(makeUser("PBS_OPERATOR", 5, 3), spike()), false);
  assert.equal(canReviewAnomaly(makeUser("PBS_REPORT_VIEWER", 5, 4), spike()), false);
  assert.equal(canReviewAnomaly(makeUser("SUPER_ADMIN", null, 1), spike()), true);
  assert.equal(canReviewAnomaly(null, spike()), false);
});

test("entries:approve alone does not allow review, and anomalies:review alone does", () => {
  const base = makeUser("PBS_OPERATOR", 5, 9);
  const approverOnly = { ...base, permissions: [...base.permissions, PERM.ENTRIES_APPROVE] };
  const reviewerOnly = { ...base, permissions: [...base.permissions, PERM.ANOMALIES_REVIEW] };
  assert.equal(canReviewAnomaly(approverOnly, spike()), false);
  assert.equal(canReviewAnomaly(reviewerOnly, spike()), true);
});

test("review needs an explicit outcome and a trimmed note of 3 to 1000 characters", () => {
  assert.deepEqual(buildReview({ status: "DISMISSED", note: "  meter re-read  " }), { ok: true, body: { status: "DISMISSED", note: "meter re-read" } });
  assert.deepEqual(buildReview({ status: "CONFIRMED", note: "real fault" }), { ok: true, body: { status: "CONFIRMED", note: "real fault" } });
  const none = buildReview({ status: "", note: "fine note" });
  assert.equal(none.ok, false);
  assert.match((none as { errors: { status?: string } }).errors.status ?? "", /dismiss or confirm/);
  for (const note of ["", "  ", "ab", "  a  "]) {
    const r = buildReview({ status: "DISMISSED", note });
    assert.equal(r.ok, false, JSON.stringify(note));
    assert.match((r as { errors: { note?: string } }).errors.note ?? "", /at least 3/);
  }
  assert.equal(buildReview({ status: "DISMISSED", note: "x".repeat(NOTE_MAX) }).ok, true);
  const long = buildReview({ status: "DISMISSED", note: "x".repeat(NOTE_MAX + 1) });
  assert.match((long as { errors: { note?: string } }).errors.note ?? "", /At most 1000/);
});

test("both review errors are reported together", () => {
  const r = buildReview({ status: "", note: "" });
  assert.equal(r.ok, false);
  const e = (r as { errors: { status?: string; note?: string } }).errors;
  assert.ok(e.status && e.note);
});

test("review failures: 409 and 404 get friendly wording, everything else is left to the generic handler", () => {
  assert.match(reviewErrorMessage({ status: 409 }) ?? "", /already reviewed/);
  assert.match(reviewErrorMessage({ status: 404 }) ?? "", /no longer available/);
  assert.equal(reviewErrorMessage({ status: 500 }), null);
  assert.equal(reviewErrorMessage(null), null);
});
