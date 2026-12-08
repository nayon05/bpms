import assert from "node:assert/strict";
import { test } from "node:test";
import type { Grid, Pbs } from "../api/types.ts";
import {
  ALL_LAYERS, applyFilters, bboxOf, boundsIntersect, buildMapLayers, DEFAULT_VIEW, fitBounds, inBounds, locate, locationNotices, polygonsFrom,
  toLatLng, type MapFilters,
} from "./map.ts";

const pbs = (id: number, over: Partial<Pbs> = {}): Pbs => ({
  id, zone_id: 1, code: `P${id}`, name: `Pbs ${id}`, address_line: null, division: null, district: null, upazila: null, postal_code: null,
  contact_phone: null, contact_email: null, latitude: null, longitude: null, service_area: null, is_active: true, ...over,
});
const grid = (id: number, over: Partial<Grid> = {}): Grid => ({
  id, code: `G${id}`, name: `Grid ${id}`, address_line: null, division: null, district: null, upazila: null, elevation_m: null,
  latitude: null, longitude: null, site_boundary: null, is_active: true, ...over,
});
const square = (lon: number, lat: number, d = 0.1) => [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]];
const F = (over: Partial<MapFilters> = {}): MapFilters => ({ zoneId: null, text: "", bounds: null, layers: ALL_LAYERS, ...over });

test("a location is drawn only when both coordinates are valid; nothing stored is 'missing', not a guess", () => {
  assert.deepEqual(locate(23.8, 90.4), { kind: "ok", position: [23.8, 90.4] });
  assert.deepEqual(locate(null, null), { kind: "missing" });
  assert.deepEqual(locate(undefined, undefined), { kind: "missing" });
});

test("incomplete, out-of-range, non-finite and exactly (0, 0) locations are invalid and never drawn", () => {
  for (const [la, lo] of [[23.8, null], [null, 90.4], [91, 90], [-91, 90], [23, 181], [23, -181], [Number.NaN, 90], [23, Number.POSITIVE_INFINITY], [0, 0]] as const) {
    assert.equal(locate(la, lo).kind, "invalid", `${la},${lo}`);
  }
  assert.equal(locate(0, 90).kind, "ok");          // only the exact placeholder pair is rejected
});

test("GeoJSON positions are [lon, lat] and are swapped to [lat, lon]; junk is rejected", () => {
  assert.deepEqual(toLatLng([90.4, 23.8]), [23.8, 90.4]);
  assert.deepEqual(toLatLng([90.4, 23.8, 12]), [23.8, 90.4]);
  assert.equal(toLatLng([23.8, 190]), null);        // longitude/latitude given the wrong way round and out of range
  assert.equal(toLatLng(["90", "23"]), null);
  assert.equal(toLatLng([90]), null);
  assert.equal(toLatLng(null), null);
});

test("polygons: Polygon, MultiPolygon, and null input", () => {
  const one = polygonsFrom({ type: "Polygon", coordinates: square(90, 23) });
  assert.equal(one.invalid, false);
  assert.equal(one.polygons.length, 1);
  assert.deepEqual(one.polygons[0]?.[0]?.[0], [23, 90]);
  const many = polygonsFrom({ type: "MultiPolygon", coordinates: [square(90, 23), square(91, 24)] });
  assert.equal(many.polygons.length, 2);
  assert.deepEqual(polygonsFrom(null), { polygons: [], invalid: false });
  assert.deepEqual(polygonsFrom(undefined), { polygons: [], invalid: false });
});

test("unusable geometry is dropped and flagged, never partly drawn or silently accepted", () => {
  assert.equal(polygonsFrom({ type: "Point", coordinates: [90, 23] }).invalid, true);
  assert.equal(polygonsFrom({ type: "Point", coordinates: [90, 23] }).polygons.length, 0);
  const badRing = polygonsFrom({ type: "Polygon", coordinates: [[[90, 23], [91, 23], [200, 24], [90, 23]]] });   // one bad position drops the whole ring
  assert.equal(badRing.invalid, true);
  assert.equal(badRing.polygons.length, 0);
  const tooShort = polygonsFrom({ type: "Polygon", coordinates: [[[90, 23], [91, 23]]] });
  assert.equal(tooShort.polygons.length, 0);
  assert.equal(polygonsFrom({ type: "Polygon", coordinates: "x" }).invalid, true);
  assert.equal(polygonsFrom({ type: "MultiPolygon", coordinates: "x" }).invalid, true);
});

test("a bad hole drops only the hole; a bad outer ring drops that polygon but keeps the others", () => {
  const withBadHole = polygonsFrom({ type: "Polygon", coordinates: [...square(90, 23), [[90.01, 23.01], [999, 1], [90.02, 23.02]]] });
  assert.equal(withBadHole.invalid, true);
  assert.equal(withBadHole.polygons[0]?.length, 1);                  // outer ring kept, hole dropped
  const mixed = polygonsFrom({ type: "MultiPolygon", coordinates: [[[[999, 999], [1, 1], [2, 2]]], square(91, 24)] });
  assert.equal(mixed.invalid, true);
  assert.equal(mixed.polygons.length, 1);
});

test("layers: counts located, missing and invalid separately; nothing without a location is plotted", () => {
  const layers = buildMapLayers(
    [pbs(1, { latitude: 23.8, longitude: 90.4 }), pbs(2), pbs(3, { latitude: 0, longitude: 0 }), pbs(4, { service_area: { type: "Polygon", coordinates: square(90, 23) } })],
    [grid(1, { latitude: 24, longitude: 91 }), grid(2), grid(3, { site_boundary: { type: "Point", coordinates: [1, 1] } })],
  );
  assert.deepEqual(layers.counts, {
    pbsTotal: 4, pbsLocated: 1, pbsWithoutLocation: 2, pbsAreas: 1,
    gridsTotal: 3, gridsLocated: 1, gridsWithoutLocation: 2, gridBoundaries: 0, invalidLocations: 1, invalidGeometries: 1,
  });
  assert.deepEqual(layers.points.map((p) => `${p.kind}${p.id}`), ["PBS1", "GRID1"]);
  assert.deepEqual(layers.areas.map((a) => `${a.kind}${a.id}`), ["PBS_SERVICE_AREA4"]);
});

test("grid site boundaries are a separate kind from PBS service areas", () => {
  const l = buildMapLayers([pbs(1, { service_area: { type: "Polygon", coordinates: square(90, 23) } })], [grid(1, { site_boundary: { type: "Polygon", coordinates: square(91, 24, 0.001) } })]);
  assert.deepEqual(l.areas.map((a) => a.kind).sort(), ["GRID_SITE_BOUNDARY", "PBS_SERVICE_AREA"]);
  assert.equal(l.areas.find((a) => a.kind === "GRID_SITE_BOUNDARY")?.zoneId, null);
});

test("notices state what is missing in plain words, singular and plural, and are empty when nothing is missing", () => {
  const none = buildMapLayers([pbs(1, { latitude: 23.8, longitude: 90.4 })], []);
  assert.deepEqual(locationNotices(none.counts), []);
  const n = locationNotices(buildMapLayers([pbs(1), pbs(2)], [grid(1)]).counts);
  assert.deepEqual(n, ["2 of 2 PBS have no location yet.", "1 of 1 Grid has no location yet."]);
  const many = locationNotices(buildMapLayers([], [grid(1), grid(2), grid(3, { latitude: 24, longitude: 91 })]).counts);
  assert.deepEqual(many, ["2 of 3 Grids have no location yet."]);
  assert.deepEqual(locationNotices(buildMapLayers([], [grid(1), grid(2, { latitude: 24, longitude: 91 })]).counts), ["1 of 2 Grids has no location yet."]);
  const inv = locationNotices(buildMapLayers([pbs(1, { latitude: 0, longitude: 0 })], []).counts);
  assert.match(inv.join(" "), /1 stored location was not drawn because it is incomplete, out of range, or exactly \(0, 0\)/);
});

const sample = () => buildMapLayers(
  [
    pbs(1, { zone_id: 1, latitude: 23.8, longitude: 90.4, district: "Gazipur", upazila: "Kaliakair", service_area: { type: "Polygon", coordinates: square(90.3, 23.7) } }),
    pbs(2, { zone_id: 2, latitude: 24.9, longitude: 91.9, district: "Sylhet", is_active: false }),
  ],
  [
    grid(1, { latitude: 23.9, longitude: 90.5, district: "Gazipur", site_boundary: { type: "Polygon", coordinates: square(90.5, 23.9, 0.01) } }),
    grid(2, { latitude: 22.3, longitude: 91.8, district: "Chattogram" }),
  ],
);
const ids = (r: { points: { kind: string; id: number }[] }) => r.points.map((p) => `${p.kind}${p.id}`);

test("no filter keeps everything", () => {
  const r = applyFilters(sample(), F());
  assert.deepEqual(ids(r), ["PBS1", "PBS2", "GRID1", "GRID2"]);
  assert.equal(r.areas.length, 2);
});

test("the Zone filter narrows PBS only: Grids belong to no Zone and are never hidden by it", () => {
  const r = applyFilters(sample(), F({ zoneId: 2 }));
  assert.deepEqual(ids(r), ["PBS2", "GRID1", "GRID2"]);
  assert.deepEqual(r.areas.map((a) => a.kind), ["GRID_SITE_BOUNDARY"]);       // PBS 1's area (zone 1) is gone, the grid boundary stays
});

test("text filter matches name, code, district and upazila, case-insensitively, on PBS and Grids", () => {
  assert.deepEqual(ids(applyFilters(sample(), F({ text: "  gazipur " }))), ["PBS1", "GRID1"]);
  assert.deepEqual(ids(applyFilters(sample(), F({ text: "KALIAKAIR" }))), ["PBS1"]);
  assert.deepEqual(ids(applyFilters(sample(), F({ text: "g2" }))), ["GRID2"]);
  assert.deepEqual(ids(applyFilters(sample(), F({ text: "nowhere" }))), []);
  assert.equal(applyFilters(sample(), F({ text: "gazipur" })).areas.length, 2);       // areas follow their owner's text
});

test("layer toggles hide whole kinds independently", () => {
  const off = { pbsPoints: false, pbsAreas: false, gridPoints: true, gridBoundaries: false };
  const r = applyFilters(sample(), F({ layers: off }));
  assert.deepEqual(ids(r), ["GRID1", "GRID2"]);
  assert.equal(r.areas.length, 0);
});

test("bounds filter: points inside, areas that intersect the view", () => {
  const view = { south: 23.5, west: 90.0, north: 24.0, east: 90.6 };       // around Gazipur
  const r = applyFilters(sample(), F({ bounds: view }));
  assert.deepEqual(ids(r), ["PBS1", "GRID1"]);
  assert.equal(r.areas.length, 2);
  const farAway = applyFilters(sample(), F({ bounds: { south: 10, west: 10, north: 11, east: 11 } }));
  assert.deepEqual(ids(farAway), []);
  assert.equal(farAway.areas.length, 0);
});

test("geometry helpers", () => {
  const b = bboxOf([[[[1, 2], [3, 4], [2, 9]]]]);
  assert.deepEqual(b, { south: 1, north: 3, west: 2, east: 9 });
  assert.equal(bboxOf([]), null);
  assert.ok(inBounds([2, 3], { south: 1, north: 3, west: 2, east: 9 }));
  assert.ok(!inBounds([4, 3], { south: 1, north: 3, west: 2, east: 9 }));
  assert.ok(boundsIntersect({ south: 0, north: 2, west: 0, east: 2 }, { south: 2, north: 3, west: 2, east: 3 }));      // touching counts
  assert.ok(!boundsIntersect({ south: 0, north: 1, west: 0, east: 1 }, { south: 2, north: 3, west: 2, east: 3 }));
});

test("fit bounds covers points and areas, and is null when there is nothing to fit", () => {
  const l = sample();
  const fit = fitBounds(l.points, l.areas);
  assert.ok(fit);
  assert.equal(fit.south, 22.3);
  assert.equal(fit.north, 24.9);
  assert.equal(fit.west, 90.3);
  assert.equal(fit.east, 91.9);
  assert.equal(fitBounds([], []), null);
});

test("the default view is only a viewport (centre of the country), with a sensible zoom", () => {
  assert.equal(DEFAULT_VIEW.zoom, 7);
  assert.ok(DEFAULT_VIEW.center[0] > 20 && DEFAULT_VIEW.center[0] < 27);
});

test("inputs are not mutated", () => {
  const input = [pbs(1, { latitude: 23.8, longitude: 90.4 })];
  const copy = JSON.stringify(input);
  buildMapLayers(input, []);
  assert.equal(JSON.stringify(input), copy);
});
