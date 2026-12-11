import assert from "node:assert/strict";
import { test } from "node:test";
import { aggBreakdown, aggContributions, aggExcluded, aggMissing, aggValueCaption } from "./aggregateForecast.ts";

const H = { status: "PARTIAL" as const, value: "250.000", available_feeder_count: 2, total_feeder_count: 3 };

test("a PARTIAL value names its own level and is never a total; MISSING never shows a number", () => {
  for (const level of ["Grid", "Zone", "BREB", "PBS"] as const) {
    assert.equal(aggValueCaption(H, level), `Partial: 2 of 3 feeders, not a ${level} total`);
    assert.equal(aggValueCaption({ ...H, status: "COMPLETE" }, level), `${level} total`);
    assert.equal(aggValueCaption({ ...H, status: "MISSING", value: null }, level), "No forecast");
  }
  assert.equal(aggValueCaption({ ...H, status: "PARTIAL", value: null }, "Zone"), "No forecast");  // never a number from nothing
});

test("lists show what the server sent, in its order, without arithmetic", () => {
  assert.equal(aggMissing([]), "None");
  assert.equal(aggContributions([]), "—");
  assert.equal(aggExcluded([]), "None");
  assert.equal(aggBreakdown([]), "—");
  assert.equal(
    aggBreakdown([{ kind: "ZONE", id: 1, code: "ZN", status: "PARTIAL", forecast_mw: "0.000", available_feeder_count: 1, total_feeder_count: 2 }]),
    "ZN Partial 0.000",  // a real zero stays a value
  );
});
