import assert from "node:assert/strict";
import { test } from "node:test";
import { classify, describeError, fieldErrorsFromDetails, isErrorLike } from "./apiErrors.ts";

const err = (status: number, message = "msg", code = "x", details?: unknown) => ({ status, code, message, details });

test("validation details map onto form fields", () => {
  const d = [
    { loc: ["body", "latitude"], msg: "must be between -90 and 90" },
    { loc: ["body", "latitude"], msg: "second problem" },
    { loc: ["body", "service_area", "type"], msg: "bad geometry" },
    { loc: ["query", "limit"], msg: "too big" },
    { loc: [], msg: "whole-form problem" },
    { msg: 42 },
  ];
  assert.deepEqual(fieldErrorsFromDetails(d), {
    latitude: "must be between -90 and 90; second problem", service_area: "bad geometry", limit: "too big", _form: "whole-form problem",
  });
  assert.deepEqual(fieldErrorsFromDetails(undefined), {});
  assert.deepEqual(fieldErrorsFromDetails("nope"), {});
});

test("failure classification", () => {
  assert.equal(classify(err(0)), "network");
  assert.equal(classify(err(401)), "auth");
  assert.equal(classify(err(403)), "forbidden");
  assert.equal(classify(err(404)), "not_found");
  assert.equal(classify(err(409)), "conflict");
  assert.equal(classify(err(422)), "validation");
  assert.equal(classify(err(429)), "rate_limited");
  assert.equal(classify(err(503)), "server");
  assert.equal(classify(err(418)), "unknown");
  assert.equal(classify(new Error("x")), "unknown");
  assert.equal(isErrorLike(null), false);
});

test("messages: the server's wording is kept for conflicts and validation, softened for infrastructure problems", () => {
  assert.equal(describeError(err(409, "Date range overlaps an existing assignment for this feeder")), "Date range overlaps an existing assignment for this feeder");
  assert.match(describeError(err(429)), /Too many attempts/);
  assert.match(describeError(err(500, "internal")), /server had a problem/);
  assert.equal(describeError(err(0, "Cannot reach the server.")), "Cannot reach the server.");
  assert.match(describeError(new Error("boom")), /unexpected/);
});
