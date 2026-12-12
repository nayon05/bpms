import assert from "node:assert/strict";
import { test } from "node:test";
import { idParam, isEmptyPlace, NO_PLACE, placeQuery, readPlace, showZoneFilter, withGrid, withZone, writePlace } from "./place.ts";

test("Zone is offered only to accounts that read PBS in more than one Zone", () => {
  assert.equal(showZoneFilter("ALL", []), true);
  assert.equal(showZoneFilter("PBS", [1]), false);
  assert.equal(showZoneFilter("GRANTED", [1, 1]), false);
  assert.equal(showZoneFilter("GRANTED", [1, 2]), true);
  assert.equal(showZoneFilter("NONE", [1, 2]), false);
  assert.equal(showZoneFilter(undefined, [1, 2]), false);
});

test("a new Zone clears the PBS; a new Grid drops a feeder of another Grid", () => {
  const p = { zoneId: 1, pbsId: 7, gridId: null, feederId: 40 };
  assert.deepEqual(withZone(p, 2), { zoneId: 2, pbsId: null, gridId: null, feederId: 40 });
  const grids: Record<number, number> = { 40: 3, 41: 4 };
  const grid = (id: number) => grids[id];
  assert.deepEqual(withGrid(p, 3, grid), { ...p, gridId: 3 });
  assert.deepEqual(withGrid(p, 4, grid), { ...p, gridId: 4, feederId: null });
  assert.deepEqual(withGrid(p, null, grid), { ...p, gridId: null });
});

test("place query parameters and emptiness", () => {
  assert.equal(isEmptyPlace(NO_PLACE), true);
  assert.equal(isEmptyPlace({ ...NO_PLACE, feederId: 1 }), false);
  assert.deepEqual(placeQuery({ zoneId: 1, pbsId: null, gridId: 3, feederId: null }), { zone_id: 1, pbs_id: null, grid_id: 3, feeder_id: null });
});

test("the place round-trips through the URL and junk ids are ignored", () => {
  const written = writePlace(new URLSearchParams("limit=50&pbs=9"), { zoneId: 2, pbsId: null, gridId: 3, feederId: null });
  assert.equal(written.toString(), "limit=50&zone=2&grid=3");
  assert.deepEqual(readPlace(written), { zoneId: 2, pbsId: null, gridId: 3, feederId: null });
  for (const junk of ["0", "-1", "1.5", "abc", "", "1e3", " 4"]) assert.equal(idParam(junk), null, junk);
  assert.equal(idParam("12"), 12);
  assert.deepEqual(readPlace(new URLSearchParams("zone=x&feeder=0")), NO_PLACE);
});
