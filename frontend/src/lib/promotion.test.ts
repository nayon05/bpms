import assert from "node:assert/strict";
import { test } from "node:test";
import { parseCriteria, parseHorizons, type CriteriaForm } from "./promotion.ts";

const good: CriteriaForm = { min_relative_wape_improvement_pct: "5", max_abs_bias_pct: "3.5", min_folds: "4", min_test_rows: "500", required_horizons: "1, 24" };

test("valid criteria parse to numbers", () => {
  const r = parseCriteria(good);
  assert.ok(r.ok);
  assert.deepEqual(r.value, { min_relative_wape_improvement_pct: 5, max_abs_bias_pct: 3.5, min_folds: 4, min_test_rows: 500, required_horizons: [1, 24] });
});

test("EVERY field is required: an empty input is an error, never zero", () => {
  const r = parseCriteria({ min_relative_wape_improvement_pct: "", max_abs_bias_pct: " ", min_folds: "", min_test_rows: "", required_horizons: "" });
  assert.ok(!r.ok);
  assert.deepEqual(Object.keys(r.errors).sort(), ["max_abs_bias_pct", "min_folds", "min_relative_wape_improvement_pct", "min_test_rows", "required_horizons"]);
  for (const msg of Object.values(r.errors)) assert.equal(msg, "Required");
});

test("bounds and integer rules mirror the backend", () => {
  const bad = (patch: Partial<CriteriaForm>, field: keyof CriteriaForm) => {
    const r = parseCriteria({ ...good, ...patch });
    assert.ok(!r.ok, field);
    assert.ok(r.errors[field], field);
  };
  bad({ min_relative_wape_improvement_pct: "101" }, "min_relative_wape_improvement_pct");
  bad({ min_relative_wape_improvement_pct: "abc" }, "min_relative_wape_improvement_pct");
  bad({ max_abs_bias_pct: "-1" }, "max_abs_bias_pct");
  bad({ min_folds: "0" }, "min_folds");
  bad({ min_folds: "2.5" }, "min_folds");
  bad({ min_test_rows: "0" }, "min_test_rows");
  assert.ok(parseCriteria({ ...good, min_relative_wape_improvement_pct: "-1000" }).ok);   // lower bound is inclusive
});

test("horizon lists", () => {
  assert.deepEqual(parseHorizons("1 6 24"), [1, 6, 24]);
  assert.deepEqual(parseHorizons("24"), [24]);
  for (const bad of ["", "0", "25", "1,1", "1;2", "a", "1.5"]) assert.equal(typeof parseHorizons(bad), "string", bad);
});
