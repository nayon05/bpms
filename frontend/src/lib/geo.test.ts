import assert from "node:assert/strict";
import { test } from "node:test";
import { parseGeoJsonPolygon, validateLatLon } from "./geo.ts";

test("coordinates: both or neither, within range", () => {
  assert.deepEqual(validateLatLon("", " "), { ok: true, latitude: null, longitude: null });
  assert.deepEqual(validateLatLon("23.8", "90.4"), { ok: true, latitude: 23.8, longitude: 90.4 });
  const one = validateLatLon("23.8", "");
  assert.ok(!one.ok);
  assert.match(one.errors.longitude ?? "", /both/);
  const range = validateLatLon("95", "190");
  assert.ok(!range.ok);
  assert.match(range.errors.latitude ?? "", /between -90 and 90/);
  assert.match(range.errors.longitude ?? "", /between -180 and 180/);
  assert.ok(!validateLatLon("abc", "1").ok);
  assert.ok(validateLatLon("-90", "-180").ok && validateLatLon("90", "180").ok);   // inclusive bounds
});

const square = { type: "Polygon", coordinates: [[[90, 23], [91, 23], [91, 24], [90, 24], [90, 23]]] };

test("GeoJSON polygons: empty is allowed, structure is checked", () => {
  assert.deepEqual(parseGeoJsonPolygon("  "), { ok: true, value: null });
  const ok = parseGeoJsonPolygon(JSON.stringify(square));
  assert.ok(ok.ok && ok.value?.type === "Polygon");
  const multi = parseGeoJsonPolygon(JSON.stringify({ type: "MultiPolygon", coordinates: [square.coordinates] }));
  assert.ok(multi.ok);
});

test("GeoJSON polygons: bad input gives a specific message", () => {
  const msg = (text: string) => { const r = parseGeoJsonPolygon(text); assert.ok(!r.ok); return r.error; };
  assert.match(msg("{not json"), /not valid JSON/);
  assert.match(msg(JSON.stringify({ type: "Point", coordinates: [0, 0] })), /Polygon or MultiPolygon/);
  assert.match(msg(JSON.stringify({ type: "Feature", geometry: square })), /Polygon or MultiPolygon/);   // geometry only
  assert.match(msg(JSON.stringify({ type: "Polygon", coordinates: [] })), /at least one ring/);
  assert.match(msg(JSON.stringify({ type: "Polygon", coordinates: [[[0, 0], [1, 1], [0, 0]]] })), /at least 4/);
  assert.match(msg(JSON.stringify({ type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 1]]] })), /closed/);
  assert.match(msg(JSON.stringify({ type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 95], [0, 0]]] })), /within longitude/);
  assert.match(msg(JSON.stringify({ type: "Polygon", coordinates: [[["a", 0], [1, 0], [1, 1], [0, 1], ["a", 0]]] })), /longitude, latitude/);
  assert.match(msg(JSON.stringify({ type: "MultiPolygon" })), /Coordinates are missing/);
});
