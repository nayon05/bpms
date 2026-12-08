import assert from "node:assert/strict";
import { test } from "node:test";
import { buildTargetSpec, describeSpec } from "./targetSpec.ts";

test("measured and entered targets are a single column", () => {
  assert.deepEqual(buildTargetSpec("OPERATOR_ENTERED", "demand_mw", []), { ok: true, spec: { type: "COLUMN", column: "demand_mw" } });
  assert.equal(buildTargetSpec("MEASURED", "voltage", []).ok, false);
});

test("derived targets are linear combinations with validated coefficients", () => {
  const r = buildTargetSpec("DERIVED", "", [{ column: "received_from_grid_mw", coefficient: "1" }, { column: "loadshed_mw", coefficient: "-0.5" }]);
  assert.deepEqual(r, { ok: true, spec: { type: "LINEAR", terms: [{ column: "received_from_grid_mw", coefficient: 1 }, { column: "loadshed_mw", coefficient: -0.5 }] } });
  assert.equal(buildTargetSpec("DERIVED", "", []).ok, false);
  assert.equal(buildTargetSpec("DERIVED", "", [{ column: "demand_mw", coefficient: "0" }]).ok, false);
  assert.equal(buildTargetSpec("DERIVED", "", [{ column: "demand_mw", coefficient: "5000" }]).ok, false);
  assert.equal(buildTargetSpec("DERIVED", "", [{ column: "demand_mw", coefficient: "" }]).ok, false);
  assert.equal(buildTargetSpec("DERIVED", "", [{ column: "demand_mw", coefficient: "1" }, { column: "demand_mw", coefficient: "2" }]).ok, false);
  assert.equal(buildTargetSpec("SOMETHING", "demand_mw", []).ok, false);
});

test("specs are described in plain words", () => {
  assert.equal(describeSpec({ type: "COLUMN", column: "demand_mw" }), "demand_mw");
  assert.equal(describeSpec({ type: "LINEAR", terms: [{ column: "received_from_grid_mw", coefficient: 1 }, { column: "loadshed_mw", coefficient: -2 }] }),
    "received_from_grid_mw \u2212 2 \u00d7 loadshed_mw");
  assert.equal(describeSpec(null), "(unknown)");
});
