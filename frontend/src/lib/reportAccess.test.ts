import assert from "node:assert/strict";
import test from "node:test";
import { PERMISSIONS } from "../contract/generated.ts";
import {
  buildGrantBody, canManageReportAccess, grantFormProblems, grantFormValid, grantReasonProblem, grantStateLabel, revokedByLabel,
  scopeDescription, validToProblem,
} from "./reportAccess.ts";
import { makeUser } from "./testing.ts";

const TODAY = "2026-12-09";
const OK = { userId: 5, pbsId: 2, validTo: "", reason: " regional audit " };

test("only a Super Admin holding report_access:manage manages grants (D-04)", () => {
  assert.equal(PERMISSIONS.REPORT_ACCESS_MANAGE, "report_access:manage");
  assert.equal(canManageReportAccess(makeUser("SUPER_ADMIN")), true);
  assert.equal(canManageReportAccess(makeUser("PBS_ADMIN")), false);
  assert.equal(canManageReportAccess({ ...makeUser("PBS_ADMIN"), roles: ["REB_ADMIN"], pbs_id: null, permissions: ["report_access:manage"] }), true);
  assert.equal(canManageReportAccess({ ...makeUser("PBS_ADMIN"), roles: ["REB_OPERATOR"], pbs_id: null, permissions: ["report_access:manage"] }), false);
  assert.equal(canManageReportAccess({ ...makeUser("PBS_ADMIN"), permissions: ["report_access:manage"] }), false);
  assert.equal(canManageReportAccess({ ...makeUser("SUPER_ADMIN"), permissions: [] }), false);
  assert.equal(canManageReportAccess(undefined), false);
});

test("the end date is optional, inclusive and never in the past", () => {
  assert.equal(validToProblem("", TODAY), null);
  assert.equal(validToProblem(TODAY, TODAY), null);
  assert.equal(validToProblem("2027-01-31", TODAY), null);
  assert.match(validToProblem("2026-12-08", TODAY) ?? "", /today or later/);
  assert.match(validToProblem("31/01/2027", TODAY) ?? "", /as a date/);
});

test("a reason of 3 to 500 characters is required", () => {
  assert.match(grantReasonProblem("  a ") ?? "", /at least 3/);
  assert.equal(grantReasonProblem("abc"), null);
  assert.match(grantReasonProblem("x".repeat(501)) ?? "", /at most 500/);
});

test("the viewer's own PBS and missing choices are refused before sending", () => {
  assert.ok(grantFormValid(grantFormProblems(OK, 1, TODAY)));
  assert.match(grantFormProblems(OK, 2, TODAY).pbsId ?? "", /own PBS/);
  const empty = grantFormProblems({ ...OK, userId: null, pbsId: null }, 1, TODAY);
  assert.match(empty.userId ?? "", /report viewer/);
  assert.match(empty.pbsId ?? "", /Choose a PBS/);
});

test("the body carries exactly four fields, a null end date when none is given, and a trimmed reason", () => {
  assert.deepEqual(buildGrantBody(OK, 1, TODAY), { user_id: 5, pbs_id: 2, valid_to: null, reason: "regional audit" });
  assert.deepEqual(buildGrantBody({ ...OK, validTo: "2027-01-31" }, 1, TODAY).valid_to, "2027-01-31");
  assert.throws(() => buildGrantBody({ ...OK, pbsId: 1 }, 1, TODAY));
});

test("states, automatic revocation and the profile scope line read plainly", () => {
  assert.deepEqual(["ACTIVE", "ENDED", "REVOKED"].map(grantStateLabel), ["Active", "Ended", "Revoked"]);
  assert.equal(revokedByLabel(null, null, String), "");
  assert.equal(revokedByLabel("2026-12-09T10:00:00Z", null, String), "Automatic");
  assert.equal(revokedByLabel("2026-12-09T10:00:00Z", 3, (id) => `user ${id}`), "user 3");
  const label = (id: number) => `PBS ${id}`;
  assert.equal(scopeDescription({ scope: "ALL", scope_pbs_id: null }, label), "All PBS organizations");
  assert.equal(scopeDescription({ scope: "PBS", scope_pbs_id: 1 }, label), "PBS 1 (own PBS) only");
  assert.equal(scopeDescription({ scope: "PBS", scope_pbs_id: 1, extra_pbs_ids: [2, 3] }, label),
    "PBS 1 (own PBS), plus read-only access to PBS 2, PBS 3");
  assert.equal(scopeDescription({ scope: "NONE", scope_pbs_id: null }, label), "None");
  assert.equal(scopeDescription({ scope: "GRANTED", scope_pbs_id: null }, label), "No PBS granted yet");
  assert.equal(scopeDescription({ scope: "GRANTED", scope_pbs_id: null, extra_pbs_ids: [2, 3] }, label),
    "Read-only access to PBS 2, PBS 3 (granted)");
});
