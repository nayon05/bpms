import assert from "node:assert/strict";
import test from "node:test";
import { PERMISSIONS } from "../contract/generated.ts";
import {
  buildEligibilityBody, canConfigureEligibility, ELIGIBLE_CHOICES, eligibilityFormProblems, eligibilityFormValid, inWorkflowOrder,
  policyCaption, statusesProblem,
} from "./eligibility.ts";
import { makeUser } from "./testing.ts";

const NOW = "2026-12-09T10:00:00+06:00";
const POLICY = ["APPROVED", "CORRECTED", "LOCKED"];

test("DRAFT is never a choice and the permission comes from the contract (D-02)", () => {
  assert.deepEqual([...ELIGIBLE_CHOICES], ["SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"]);
  assert.equal(PERMISSIONS.ELIGIBILITY_CONFIGURE, "eligibility:configure");
});

test("only a Super Admin holding eligibility:configure may configure the policy", () => {
  assert.equal(canConfigureEligibility(makeUser("SUPER_ADMIN")), true);
  assert.equal(canConfigureEligibility(makeUser("PBS_ADMIN")), false);
  assert.equal(canConfigureEligibility({ ...makeUser("PBS_ADMIN"), permissions: ["eligibility:configure"] }), false);
  assert.equal(canConfigureEligibility({ ...makeUser("SUPER_ADMIN"), permissions: [] }), false);
  assert.equal(canConfigureEligibility(null), false);
});

test("an empty, DRAFT-containing or unchanged set is refused before sending", () => {
  assert.match(statusesProblem([], POLICY) ?? "", /at least one/);
  assert.match(statusesProblem(["DRAFT"], POLICY) ?? "", /Only SUBMITTED/);
  assert.match(statusesProblem(["LOCKED", "APPROVED", "CORRECTED"], POLICY) ?? "", /already the policy/);
  assert.equal(statusesProblem(["SUBMITTED", ...POLICY], POLICY), null);
  assert.equal(statusesProblem(["APPROVED"], POLICY), null);
});

test("the body has exactly three fields, statuses in workflow order, and an offset time", () => {
  const input = { statuses: ["LOCKED", "SUBMITTED"], effectiveFrom: "2026-12-20T08:00", reason: "  agreed with planning  " };
  assert.ok(eligibilityFormValid(eligibilityFormProblems(input, POLICY, NOW)));
  assert.deepEqual(buildEligibilityBody(input, POLICY, NOW),
    { statuses: ["SUBMITTED", "LOCKED"], effective_from: "2026-12-20T08:00:00+06:00", reason: "agreed with planning" });
  assert.throws(() => buildEligibilityBody({ ...input, effectiveFrom: "2026-12-01T08:00" }, POLICY, NOW));
  assert.throws(() => buildEligibilityBody({ ...input, statuses: [] }, POLICY, NOW));
  assert.deepEqual(inWorkflowOrder(["LOCKED", "APPROVED"]), ["APPROVED", "LOCKED"]);
});

test("the report caption names the policy version and says when the statuses were overridden", () => {
  assert.equal(policyCaption({ eligibility_policy_version: 3, statuses_overridden: false }), "Eligibility policy v3.");
  assert.match(policyCaption({ eligibility_policy_version: 3, statuses_overridden: true }), /^Eligibility policy v3; .*instead of the policy/);
});
