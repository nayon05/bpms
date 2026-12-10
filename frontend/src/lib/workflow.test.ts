import assert from "node:assert/strict";
import { test } from "node:test";
import { PERMISSIONS, WORKFLOW_TRANSITIONS } from "../contract/generated.ts";
import { actionsFor, canEditValues } from "./workflow.ts";
import { makeUser } from "./testing.ts";

const names = (status: string, role: Parameters<typeof makeUser>[0]) => actionsFor(status, makeUser(role)).map((a) => a.action).sort();

test("hints follow the generated backend workflow and the user's permissions", () => {
  assert.deepEqual(names("DRAFT", "PBS_OPERATOR"), ["SUBMIT"]);
  assert.deepEqual(names("SUBMITTED", "PBS_OPERATOR"), []);                    // operators cannot approve
  assert.deepEqual(names("SUBMITTED", "PBS_ADMIN"), ["APPROVE", "RETURN"]);
  assert.deepEqual(names("APPROVED", "PBS_ADMIN"), ["CORRECT", "LOCK"]);
  assert.deepEqual(names("LOCKED", "PBS_ADMIN"), []);                           // unlock is super-admin only
  assert.deepEqual(names("LOCKED", "SUPER_ADMIN"), ["UNLOCK"]);
  assert.deepEqual(names("APPROVED", "PBS_REPORT_VIEWER"), []);
  assert.deepEqual(actionsFor("DRAFT", null), []);
});

test("reason and value-edit flags come straight from the backend", () => {
  const correct = actionsFor("APPROVED", makeUser("PBS_ADMIN")).find((a) => a.action === "CORRECT");
  assert.equal(correct?.reasonRequired, true);
  assert.equal(correct?.editsValues, true);
  const lock = actionsFor("APPROVED", makeUser("PBS_ADMIN")).find((a) => a.action === "LOCK");
  assert.equal(lock?.reasonRequired, false);
});

test("only DRAFT values are directly editable", () => {
  assert.equal(canEditValues("DRAFT"), true);
  for (const s of ["SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"]) assert.equal(canEditValues(s), false);
});

test("every transition permission exists in the permission vocabulary", () => {
  const all = new Set<string>(Object.values(PERMISSIONS));
  for (const t of WORKFLOW_TRANSITIONS) assert.ok(all.has(t.permission));
});
