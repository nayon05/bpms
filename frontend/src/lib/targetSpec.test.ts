import assert from "node:assert/strict";
import { test } from "node:test";
import { buildTargetSpec, describeSpec, MIXED_DEMAND_MESSAGE, OFFICIAL_DEMAND_TERMS, specUsesMixedDemand, TARGET_COLUMNS } from "./targetSpec.ts";

test("measured and entered targets are a single column", () => {
  assert.deepEqual(buildTargetSpec("OPERATOR_ENTERED", "received_from_grid_mw", []), { ok: true, spec: { type: "COLUMN", column: "received_from_grid_mw" } });
  assert.deepEqual(buildTargetSpec("MEASURED", "loss_mw", []), { ok: true, spec: { type: "COLUMN", column: "loss_mw" } });
  assert.equal(buildTargetSpec("MEASURED", "voltage", []).ok, false);
});

test("derived targets are linear combinations with validated coefficients", () => {
  const r = buildTargetSpec("DERIVED", "", [{ column: "received_from_grid_mw", coefficient: "1" }, { column: "loadshed_mw", coefficient: "-0.5" }]);
  assert.deepEqual(r, { ok: true, spec: { type: "LINEAR", terms: [{ column: "received_from_grid_mw", coefficient: 1 }, { column: "loadshed_mw", coefficient: -0.5 }] } });
  assert.equal(buildTargetSpec("DERIVED", "", []).ok, false);
  assert.equal(buildTargetSpec("DERIVED", "", [{ column: "loss_mw", coefficient: "0" }]).ok, false);
  assert.equal(buildTargetSpec("DERIVED", "", [{ column: "loss_mw", coefficient: "5000" }]).ok, false);
  assert.equal(buildTargetSpec("DERIVED", "", [{ column: "loss_mw", coefficient: "" }]).ok, false);
  assert.equal(buildTargetSpec("DERIVED", "", [{ column: "loss_mw", coefficient: "1" }, { column: "loss_mw", coefficient: "2" }]).ok, false);
  assert.equal(buildTargetSpec("SOMETHING", "loss_mw", []).ok, false);
});

test("specs are described in plain words", () => {
  assert.equal(describeSpec({ type: "COLUMN", column: "demand_mw" }), "demand_mw");
  assert.equal(describeSpec({ type: "LINEAR", terms: [{ column: "received_from_grid_mw", coefficient: 1 }, { column: "loadshed_mw", coefficient: -2 }] }),
    "received_from_grid_mw \u2212 2 \u00d7 loadshed_mw");
  assert.equal(describeSpec(null), "(unknown)");
});

test("DEM-1: no target may read demand_mw, as a column or as a term (mirrors the server)", () => {
  assert.deepEqual(buildTargetSpec("OPERATOR_ENTERED", "demand_mw", []), { ok: false, error: MIXED_DEMAND_MESSAGE });
  assert.deepEqual(buildTargetSpec("MEASURED", "demand_mw", []), { ok: false, error: MIXED_DEMAND_MESSAGE });
  assert.deepEqual(buildTargetSpec("DERIVED", "", [{ column: "received_from_grid_mw", coefficient: "1" }, { column: "demand_mw", coefficient: "1" }]),
    { ok: false, error: MIXED_DEMAND_MESSAGE });
  assert.ok(!TARGET_COLUMNS.includes("demand_mw") && TARGET_COLUMNS.length === 4);
  assert.equal(specUsesMixedDemand({ type: "COLUMN", column: "demand_mw" }), true);
  assert.equal(specUsesMixedDemand({ type: "LINEAR", terms: [{ column: "demand_mw", coefficient: 1 }] }), true);
  assert.equal(specUsesMixedDemand({ type: "COLUMN", column: "loss_mw" }), false);
  assert.equal(specUsesMixedDemand(null), false);
  assert.equal(describeSpec({ type: "COLUMN", column: "demand_mw" }), "demand_mw");    // old rows are still described
});

test("the official demand is the four components with coefficient 1", () => {
  const r = buildTargetSpec("DERIVED", "", OFFICIAL_DEMAND_TERMS.map((column) => ({ column, coefficient: "1" })));
  assert.deepEqual(r, { ok: true, spec: { type: "LINEAR", terms: [
    { column: "local_generation_mw", coefficient: 1 }, { column: "received_from_grid_mw", coefficient: 1 },
    { column: "loadshed_mw", coefficient: 1 }, { column: "loss_mw", coefficient: 1 }] } });
  assert.equal(describeSpec(r.ok ? r.spec : null), "local_generation_mw + received_from_grid_mw + loadshed_mw + loss_mw");
});
