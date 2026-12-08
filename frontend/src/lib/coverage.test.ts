import assert from "node:assert/strict";
import test from "node:test";
import type { ScheduleCoverage, UnscheduledPbs } from "../api/types.ts";
import { coverageDetail, coverageKindLabel, coverageStatusLabel, coverageSummary, coverageTruncated } from "./coverage.ts";

const item = (o: Partial<UnscheduledPbs>): UnscheduledPbs => ({ pbs_id: 1, code: "P1", name: "One", status: "NEVER_ASSIGNED", next_start: null, last_end: null, ...o });
const cov = (o: Partial<ScheduleCoverage>): ScheduleCoverage => ({ kind: "TOU", as_of: "2026-12-04", pbs_total: 80, covered_total: 77, unscheduled_total: 3, limit: 25, offset: 0, items: [], ...o });

test("every status has its own plain label and an unknown one is shown as is", () => {
  const labels = ["NEVER_ASSIGNED", "STARTS_LATER", "ENDED", "GAP"].map(coverageStatusLabel);
  assert.equal(new Set(labels).size, 4);
  assert.equal(coverageStatusLabel("SOMETHING_NEW"), "SOMETHING_NEW");
});

test("the detail uses only the dates the server gave and never invents one", () => {
  assert.match(coverageDetail(item({})), /explicitly; none is applied automatically/);
  assert.equal(coverageDetail(item({ status: "STARTS_LATER", next_start: "2027-01-01" })), "First schedule starts 2027-01-01.");
  assert.equal(coverageDetail(item({ status: "STARTS_LATER" })), "A schedule starts later.");
  assert.equal(coverageDetail(item({ status: "ENDED", last_end: "2026-03-31" })), "Last schedule ended 2026-03-31.");
  assert.equal(coverageDetail(item({ status: "GAP", last_end: "2026-03-31", next_start: "2027-01-01" })), "Previous schedule ended 2026-03-31; the next starts 2027-01-01.");
  assert.doesNotMatch(coverageDetail(item({ status: "GAP" })), /undefined|null/);
});

test("the summary states the server's counts and the all-clear", () => {
  assert.equal(coverageSummary(cov({})), "3 of 80 PBS have no TOU schedule on 2026-12-04.");
  assert.equal(coverageSummary(cov({ kind: "OPERATIONAL", unscheduled_total: 1 })), "1 of 80 PBS have no operational schedule on 2026-12-04.");
  assert.equal(coverageSummary(cov({ unscheduled_total: 0, covered_total: 80 })), "All 80 PBS have a TOU schedule on 2026-12-04.");
});

test("a paged list is flagged as cut, a complete one is not", () => {
  assert.equal(coverageTruncated(cov({ items: [item({}), item({ pbs_id: 2 })] })), true);                  // 2 of 3
  assert.equal(coverageTruncated(cov({ items: [item({}), item({ pbs_id: 2 }), item({ pbs_id: 3 })] })), false);
  assert.equal(coverageTruncated(cov({ offset: 2, items: [item({ pbs_id: 3 })] })), false);
  assert.equal(coverageKindLabel("TOU"), "Time-of-use (TOU) schedule");
  assert.equal(coverageKindLabel("OPERATIONAL"), "Operational schedule");
});
