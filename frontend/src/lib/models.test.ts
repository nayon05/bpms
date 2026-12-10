import assert from "node:assert/strict";
import { test } from "node:test";
import type { EvaluationSummary } from "../api/types.ts";
import {
  archiveReasonText, describeCheck, formatImprovement, horizonCards, improvementTone, modelActions,
  overallRows, parseAcceptanceFailure, validateRejectReason,
} from "./models.ts";
import { makeUser } from "./testing.ts";

const DASH = "\u2014";

test("actions mirror registry_service: promote/reject need a CANDIDATE, rollback needs an ACTIVE model with a predecessor", () => {
  const admin = makeUser("SUPER_ADMIN");
  assert.deepEqual(modelActions({ status: "CANDIDATE", supersedes_id: null }, admin), ["PROMOTE", "REJECT"]);
  assert.deepEqual(modelActions({ status: "ACTIVE", supersedes_id: 7 }, admin), ["ROLLBACK"]);
  assert.deepEqual(modelActions({ status: "ACTIVE", supersedes_id: null }, admin), []);
  assert.deepEqual(modelActions({ status: "ARCHIVED", supersedes_id: 3 }, admin), []);
  assert.deepEqual(modelActions({ status: "REJECTED", supersedes_id: null }, admin), []);
});

test("without forecast:promote no action is offered, for any role or when signed out", () => {
  for (const role of ["PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"] as const) {
    assert.deepEqual(modelActions({ status: "CANDIDATE", supersedes_id: null }, makeUser(role)), [], role);
  }
  assert.deepEqual(modelActions({ status: "CANDIDATE", supersedes_id: null }, null), []);
});

test("reject reason: at least 5 non-blank characters", () => {
  assert.ok(validateRejectReason("    ab  "));
  assert.ok(validateRejectReason(""));
  assert.equal(validateRejectReason("too noisy"), null);
  assert.ok(validateRejectReason("x".repeat(501)));
});

const summary: EvaluationSummary = {
  candidate: { n: 900, mae: 1.234, rmse: 1.9, wape: 0.0567, bias: 0.1, bias_pct: -1.25 },
  best_baseline: "SEASONAL_NAIVE_24", improvement_vs_best_baseline_pct: 12.34, n_folds_used: 4, test_rows: 900, span_days: 70,
  limitations: ["Short history"],
  horizon_1: { horizon: 1, n: 450, wape: 0.04, mae: 0.9, improvement_vs_best_baseline_pct: 20 },
  horizon_24: { horizon: 24, n: 450, wape: 0.07, mae: 1.5, improvement_vs_best_baseline_pct: -3.5 },
};

test("horizon cards: two cards always, formatted, with tone from the sign", () => {
  const [h1, h24] = horizonCards(summary);
  assert.equal(h1?.horizon, 1);
  assert.equal(h1?.wape, "4.0%");
  assert.equal(h1?.mae, "0.90 MW");
  assert.equal(h1?.improvement, "+20.0%");
  assert.equal(h1?.tone, "better");
  assert.equal(h24?.improvement, "-3.5%");
  assert.equal(h24?.tone, "worse");
});

test("missing evaluation or horizon renders dashes, never zeros", () => {
  for (const cards of [horizonCards(null), horizonCards({ ...summary, horizon_24: null })]) {
    assert.equal(cards.length, 2);
  }
  const missing = horizonCards({ ...summary, horizon_24: null })[1];
  assert.equal(missing?.available, false);
  assert.equal(missing?.n, DASH);
  assert.equal(missing?.wape, DASH);
  assert.equal(missing?.mae, DASH);
  assert.equal(missing?.improvement, DASH);
  assert.equal(missing?.tone, "unknown");
  assert.equal(horizonCards(null)[0]?.available, false);
});

test("a horizon with undefined WAPE shows a dash even though n exists", () => {
  const c = horizonCards({ ...summary, horizon_1: { horizon: 1, n: 12, wape: null, mae: null, improvement_vs_best_baseline_pct: null } })[0];
  assert.equal(c?.n, "12");
  assert.equal(c?.wape, DASH);
  assert.equal(c?.improvement, DASH);
});

test("improvement formatting and tone", () => {
  assert.equal(formatImprovement(0), "0.0%");
  assert.equal(improvementTone(0), "better");
  assert.equal(formatImprovement(null), DASH);
  assert.equal(improvementTone(Number.NaN), "unknown");
});

test("overall rows: dashes for null, bias and folds shown as measured", () => {
  const rows = Object.fromEntries(overallRows(summary).map((r) => [r.label, r.value]));
  assert.equal(rows["Candidate WAPE"], "5.7%");
  assert.equal(rows["Bias (% of mean actual)"], "-1.3%");
  assert.equal(rows["Strongest baseline"], "Seasonal naive 24");
  assert.equal(rows["Evaluation folds"], "4");
  const sparse = Object.fromEntries(overallRows({ ...summary, n_folds_used: null, span_days: null, test_rows: null, best_baseline: null }).map((r) => [r.label, r.value]));
  assert.equal(sparse["Evaluation folds"], DASH);
  assert.equal(sparse["History span (days)"], DASH);
  assert.equal(sparse["Strongest baseline"], DASH);
  assert.deepEqual(overallRows(null), []);
});

// The exact format produced by registry_service.promote_model:
//   f"{c['check']} (observed {c['observed']}, required {c['required']})" joined by "; "
test("parses the server's promotion-failure message", () => {
  const msg = "Acceptance criteria not met: folds_used (observed 2, required 4); "
    + "overall_improvement_vs_strongest_baseline_pct (observed 1.5, required 5.0); "
    + "improvement_at_horizon_24_pct (observed None, required 5.0); abs_bias_pct (observed -7.25, required 3.0)";
  const r = parseAcceptanceFailure(msg);
  assert.ok(r);
  assert.equal(r.length, 4);
  assert.deepEqual(r[0], { check: "folds_used", label: "Evaluation folds used", observed: "2", required: "4" });
  assert.equal(r[2]?.check, "improvement_at_horizon_24_pct");
  assert.equal(r[2]?.label, "WAPE improvement at the 24-hour horizon (%)");
  assert.equal(r[2]?.observed, DASH);           // Python None -> dash
  assert.equal(r[3]?.observed, "-7.25");
});

test("a single failed check parses; unrelated messages return null; a malformed body returns []", () => {
  assert.equal(parseAcceptanceFailure("Acceptance criteria not met: test_rows (observed 10, required 500)")?.length, 1);
  assert.equal(parseAcceptanceFailure("Only CANDIDATE models can be promoted (this one is ACTIVE)"), null);
  assert.deepEqual(parseAcceptanceFailure("Acceptance criteria not met: something odd"), []);
});

test("check labels: known names, horizon pattern, and a readable fallback", () => {
  assert.equal(describeCheck("abs_bias_pct"), "Absolute bias (% of mean actual)");
  assert.equal(describeCheck("improvement_at_horizon_1_pct"), "WAPE improvement at the 1-hour horizon (%)");
  assert.equal(describeCheck("new_check_name"), "New check name");
});

test("archive reasons", () => {
  assert.equal(archiveReasonText("ROLLED_BACK"), "Rolled back to the previous version");
  assert.equal(archiveReasonText(null), DASH);
  assert.equal(archiveReasonText("custom"), "custom");
});
