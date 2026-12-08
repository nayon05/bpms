import assert from "node:assert/strict";
import { test } from "node:test";
import { formatDate, formatDateTime, formatIntervalCoverage, formatMw, formatPct, formatRatioPct, relativeAge } from "./format.ts";

test("numbers: missing values render as a dash, never as zero", () => {
  assert.equal(formatMw(null), "\u2014");
  assert.equal(formatMw(undefined), "\u2014");
  assert.equal(formatMw(""), "\u2014");
  assert.equal(formatMw("abc"), "\u2014");
  assert.equal(formatMw("1234.56"), "1,234.6");
  assert.equal(formatMw(0), "0.0");
  assert.equal(formatMw(12.345, 3), "12.345");
  assert.equal(formatPct(66.667), "66.7%");
  assert.equal(formatRatioPct(0.0453), "4.5%");
  assert.equal(formatRatioPct(null), "\u2014");
});

test("date-times are shown in the business timezone", () => {
  const s = formatDateTime("2026-01-10T00:00:00Z", "Asia/Dhaka");
  assert.match(s, /2026/);
  assert.match(s, /06:00/);                                  // UTC+6
  assert.equal(formatDateTime("garbage"), "\u2014");
  assert.equal(formatDateTime(null), "\u2014");
  assert.match(formatDate("2026-01-10"), /10 Jan 2026/);
});

test("relative age buckets", () => {
  const now = new Date("2026-01-10T12:00:00Z");
  assert.equal(relativeAge("2026-01-10T11:59:40Z", now), "just now");
  assert.equal(relativeAge("2026-01-10T11:30:00Z", now), "30 min ago");
  assert.equal(relativeAge("2026-01-10T09:00:00Z", now), "3 h ago");
  assert.equal(relativeAge("2026-01-08T12:00:00Z", now), "2 d ago");
  assert.equal(relativeAge("2026-01-10T13:00:00Z", now), "in the future");
  assert.equal(relativeAge(null, now), "\u2014");
});

test("live interval coverage is a dash when nothing carried bounds, never 0%", () => {
  assert.equal(formatIntervalCoverage({}), "\u2014");
  assert.equal(formatIntervalCoverage({ n_interval: 0, interval_coverage: null }), "\u2014");
  assert.equal(formatIntervalCoverage({ n_interval: 0, interval_coverage: 0 }), "\u2014");           // a stray 0 with no sample is still no claim
  assert.equal(formatIntervalCoverage({ n_interval: 12, interval_coverage: null }), "\u2014");
  assert.equal(formatIntervalCoverage({ n_interval: 5, interval_coverage: Number.NaN }), "\u2014");
  assert.equal(formatIntervalCoverage({ interval_coverage: 0.9 }), "\u2014");                          // a percentage with no stated sample is not shown
});

test("live interval coverage shows the share and its sample size, and labels a small sample", () => {
  assert.equal(formatIntervalCoverage({ n_interval: 120, interval_coverage: 0.8083, interval_small_sample: false }), "80.8% of 120");
  assert.equal(formatIntervalCoverage({ n_interval: 5, interval_coverage: 0.6, interval_small_sample: true }), "60.0% of 5 (small sample)");
  assert.equal(formatIntervalCoverage({ n_interval: 40, interval_coverage: 0 }), "0.0% of 40");              // a real 0% IS shown when there is a sample
});

