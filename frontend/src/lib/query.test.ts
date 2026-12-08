import assert from "node:assert/strict";
import { test } from "node:test";
import { buildQuery } from "./query.ts";

test("empty and undefined values are skipped", () => {
  assert.equal(buildQuery(undefined), "");
  assert.equal(buildQuery({ a: null, b: undefined, c: "", d: [] }), "");
});

test("scalars, booleans and repeated arrays", () => {
  assert.equal(buildQuery({ a: 1, b: "x y", c: true, d: 0 }), "?a=1&b=x+y&c=true&d=0");
  assert.equal(buildQuery({ status: ["APPROVED", "LOCKED"] }), "?status=APPROVED&status=LOCKED");
});

test("values are URL-encoded", () => {
  assert.equal(buildQuery({ as_of: "2026-01-01T00:00:00+06:00" }), "?as_of=2026-01-01T00%3A00%3A00%2B06%3A00");
});
