import assert from "node:assert/strict";
import { test } from "node:test";
import { prettyEnum } from "./format.ts";
import { nextTabIndex } from "./tabs.ts";

test("arrow keys wrap, Home/End jump, other keys are ignored", () => {
  assert.equal(nextTabIndex(0, 3, "ArrowRight"), 1);
  assert.equal(nextTabIndex(2, 3, "ArrowRight"), 0);
  assert.equal(nextTabIndex(0, 3, "ArrowLeft"), 2);
  assert.equal(nextTabIndex(1, 3, "Home"), 0);
  assert.equal(nextTabIndex(0, 3, "End"), 2);
  assert.equal(nextTabIndex(0, 3, "a"), null);
  assert.equal(nextTabIndex(0, 0, "ArrowRight"), null);
});

test("enum values are shown as readable text", () => {
  assert.equal(prettyEnum("HOUR_BEGINNING"), "Hour beginning");
  assert.equal(prettyEnum("OK"), "OK");
  assert.equal(prettyEnum("DEGRADED_COMPLETENESS"), "Degraded completeness");
  assert.equal(prettyEnum(""), "");
});
