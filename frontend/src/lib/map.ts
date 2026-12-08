// Pure map logic: which PBS/Grid locations and areas may be drawn, how they are filtered, and what is reported as
// missing. Nothing here invents a coordinate or an area, and nothing implies electrical connectivity from proximity.
// No React, no Leaflet; verified by node:test.
import type { GeoJson, Grid, Pbs } from "../api/types.ts";

/** [latitude, longitude] - Leaflet order. GeoJSON positions are [longitude, latitude] and are swapped by `toLatLng`. */
export type LatLng = readonly [number, number];
export interface Bounds { south: number; west: number; north: number; east: number }

/** Initial viewport when there is nothing to fit. A view default only, not data about any PBS or Grid. */
export const DEFAULT_VIEW: { center: LatLng; zoom: number } = { center: [23.685, 90.356], zoom: 7 };

export function validLat(v: unknown): v is number { return typeof v === "number" && Number.isFinite(v) && v >= -90 && v <= 90; }
export function validLon(v: unknown): v is number { return typeof v === "number" && Number.isFinite(v) && v >= -180 && v <= 180; }

export type LocationResult =
  | { kind: "ok"; position: LatLng }
  | { kind: "missing" }
  | { kind: "invalid" };

/**
 * A stored point is drawable only when both coordinates are valid numbers. Nothing at all is "missing" (not yet
 * verified); a half pair, an out-of-range value, or exactly (0, 0) - the classic placeholder for "unknown" - is
 * "invalid" and is NOT drawn.
 */
export function locate(lat: number | null | undefined, lon: number | null | undefined): LocationResult {
  if ((lat === null || lat === undefined) && (lon === null || lon === undefined)) return { kind: "missing" };
  if (!validLat(lat) || !validLon(lon)) return { kind: "invalid" };
  if (lat === 0 && lon === 0) return { kind: "invalid" };
  return { kind: "ok", position: [lat, lon] };
}

/** GeoJSON position [lon, lat(, alt)] -> [lat, lon], or null when it is not a valid position. */
export function toLatLng(position: unknown): LatLng | null {
  if (!Array.isArray(position) || position.length < 2) return null;
  const [lon, lat] = position as unknown[];
  return validLat(lat) && validLon(lon) ? [lat, lon] : null;
}

function ringFrom(raw: unknown): LatLng[] | null {
  if (!Array.isArray(raw) || raw.length < 3) return null;
  const out: LatLng[] = [];
  for (const p of raw) {
    const ll = toLatLng(p);
    if (ll === null) return null;                       // a ring with any bad position is dropped whole, never partly drawn
    out.push(ll);
  }
  return out;
}

export interface PolygonsResult { polygons: LatLng[][][]; invalid: boolean }

/** Polygon / MultiPolygon -> polygons of rings (outer ring first). Anything unusable is dropped and flagged. */
export function polygonsFrom(geo: GeoJson | null | undefined): PolygonsResult {
  if (!geo) return { polygons: [], invalid: false };
  let polys: unknown[];
  if (geo.type === "Polygon") polys = [geo.coordinates];
  else if (geo.type === "MultiPolygon" && Array.isArray(geo.coordinates)) polys = geo.coordinates as unknown[];
  else return { polygons: [], invalid: true };
  const out: LatLng[][][] = [];
  let invalid = false;
  for (const poly of polys) {
    if (!Array.isArray(poly) || poly.length === 0) { invalid = true; continue; }
    const rings: LatLng[][] = [];
    for (let i = 0; i < poly.length; i += 1) {
      const ring = ringFrom(poly[i]);
      if (ring === null) { invalid = true; if (i === 0) break; continue; }     // bad outer ring drops the polygon, bad hole only the hole
      rings.push(ring);
    }
    if (rings.length > 0) out.push(rings);
  }
  return { polygons: out, invalid };
}

export type PointKind = "PBS" | "GRID";
export type AreaKind = "PBS_SERVICE_AREA" | "GRID_SITE_BOUNDARY";

export interface MapPoint {
  kind: PointKind; id: number; code: string; name: string; position: LatLng;
  division: string | null; district: string | null; upazila: string | null; zoneId: number | null; isActive: boolean;
}
export interface MapArea {
  kind: AreaKind; id: number; code: string; name: string; polygons: LatLng[][][];
  division: string | null; district: string | null; upazila: string | null; zoneId: number | null; isActive: boolean;
}
export interface MapCounts {
  pbsTotal: number; pbsLocated: number; pbsWithoutLocation: number; pbsAreas: number;
  gridsTotal: number; gridsLocated: number; gridsWithoutLocation: number; gridBoundaries: number;
  invalidLocations: number; invalidGeometries: number;
}
export interface MapLayers { points: MapPoint[]; areas: MapArea[]; counts: MapCounts }

export function buildMapLayers(pbs: readonly Pbs[], grids: readonly Grid[]): MapLayers {
  const points: MapPoint[] = [];
  const areas: MapArea[] = [];
  const c: MapCounts = {
    pbsTotal: pbs.length, pbsLocated: 0, pbsWithoutLocation: 0, pbsAreas: 0,
    gridsTotal: grids.length, gridsLocated: 0, gridsWithoutLocation: 0, gridBoundaries: 0, invalidLocations: 0, invalidGeometries: 0,
  };
  for (const p of pbs) {
    const loc = locate(p.latitude, p.longitude);
    if (loc.kind === "ok") {
      c.pbsLocated += 1;
      points.push({ kind: "PBS", id: p.id, code: p.code, name: p.name, position: loc.position, division: p.division, district: p.district, upazila: p.upazila, zoneId: p.zone_id, isActive: p.is_active });
    } else if (loc.kind === "missing") c.pbsWithoutLocation += 1;
    else c.invalidLocations += 1;
    const area = polygonsFrom(p.service_area);
    if (area.invalid) c.invalidGeometries += 1;
    if (area.polygons.length > 0) {
      c.pbsAreas += 1;
      areas.push({ kind: "PBS_SERVICE_AREA", id: p.id, code: p.code, name: p.name, polygons: area.polygons, division: p.division, district: p.district, upazila: p.upazila, zoneId: p.zone_id, isActive: p.is_active });
    }
  }
  for (const g of grids) {
    const loc = locate(g.latitude, g.longitude);
    if (loc.kind === "ok") {
      c.gridsLocated += 1;
      points.push({ kind: "GRID", id: g.id, code: g.code, name: g.name, position: loc.position, division: g.division, district: g.district, upazila: g.upazila, zoneId: null, isActive: g.is_active });
    } else if (loc.kind === "missing") c.gridsWithoutLocation += 1;
    else c.invalidLocations += 1;
    const area = polygonsFrom(g.site_boundary);
    if (area.invalid) c.invalidGeometries += 1;
    if (area.polygons.length > 0) {
      c.gridBoundaries += 1;
      areas.push({ kind: "GRID_SITE_BOUNDARY", id: g.id, code: g.code, name: g.name, polygons: area.polygons, division: g.division, district: g.district, upazila: g.upazila, zoneId: null, isActive: g.is_active });
    }
  }
  return { points, areas, counts: c };
}

/** Plain-language notices for everything that could not be drawn (never a guess to fill the gap). */
export function locationNotices(c: MapCounts): string[] {
  const out: string[] = [];
  if (c.pbsWithoutLocation > 0) out.push(`${c.pbsWithoutLocation} of ${c.pbsTotal} PBS ${c.pbsWithoutLocation === 1 ? "has" : "have"} no location yet.`);
  if (c.gridsWithoutLocation > 0) out.push(`${c.gridsWithoutLocation} of ${c.gridsTotal} ${c.gridsTotal === 1 ? "Grid" : "Grids"} ${c.gridsWithoutLocation === 1 ? "has" : "have"} no location yet.`);
  if (c.invalidLocations > 0) out.push(`${c.invalidLocations} stored ${c.invalidLocations === 1 ? "location was" : "locations were"} not drawn because ${c.invalidLocations === 1 ? "it is" : "they are"} incomplete, out of range, or exactly (0, 0).`);
  if (c.invalidGeometries > 0) out.push(`${c.invalidGeometries} stored ${c.invalidGeometries === 1 ? "area has" : "areas have"} unusable geometry; the unusable parts were not drawn.`);
  return out;
}

// ---------------------------------------------------------------- filtering

export interface LayerToggles { pbsPoints: boolean; pbsAreas: boolean; gridPoints: boolean; gridBoundaries: boolean }
export interface MapFilters { zoneId: number | null; text: string; bounds: Bounds | null; layers: LayerToggles }
export const ALL_LAYERS: LayerToggles = { pbsPoints: true, pbsAreas: true, gridPoints: true, gridBoundaries: true };

export function bboxOf(polygons: readonly (readonly (readonly LatLng[])[])[]): Bounds | null {
  let b: Bounds | null = null;
  for (const poly of polygons) for (const ring of poly) for (const [lat, lon] of ring) {
    b = b === null ? { south: lat, north: lat, west: lon, east: lon }
      : { south: Math.min(b.south, lat), north: Math.max(b.north, lat), west: Math.min(b.west, lon), east: Math.max(b.east, lon) };
  }
  return b;
}

export function inBounds(p: LatLng, b: Bounds): boolean {
  return p[0] >= b.south && p[0] <= b.north && p[1] >= b.west && p[1] <= b.east;
}

export function boundsIntersect(a: Bounds, b: Bounds): boolean {
  return a.south <= b.north && a.north >= b.south && a.west <= b.east && a.east >= b.west;
}

const norm = (s: string | null | undefined) => (s ?? "").trim().toLowerCase();

function matchesText(item: { code: string; name: string; division: string | null; district: string | null; upazila: string | null }, q: string): boolean {
  if (q === "") return true;
  return [item.name, item.code, item.division, item.district, item.upazila].some((f) => norm(f).includes(q));
}

/**
 * The Zone filter applies to PBS only: a Grid belongs to no Zone (its feeders may serve PBS in several), so a Zone
 * choice never hides or shows a Grid. Text matches name/code/division/district/upazila of PBS and Grids alike.
 * Areas carry their owner's name, code and administrative text, so they match the same way.
 */
export function applyFilters(layers: MapLayers, f: MapFilters): { points: MapPoint[]; areas: MapArea[] } {
  const q = norm(f.text);
  const zoneOk = (kind: PointKind | AreaKind, zoneId: number | null) => f.zoneId === null || !(kind === "PBS" || kind === "PBS_SERVICE_AREA") || zoneId === f.zoneId;
  const points = layers.points.filter((p) =>
    (p.kind === "PBS" ? f.layers.pbsPoints : f.layers.gridPoints) && zoneOk(p.kind, p.zoneId) && matchesText(p, q) && (f.bounds === null || inBounds(p.position, f.bounds)));
  const areas = layers.areas.filter((a) => {
    if (!(a.kind === "PBS_SERVICE_AREA" ? f.layers.pbsAreas : f.layers.gridBoundaries)) return false;
    if (!zoneOk(a.kind, a.zoneId)) return false;
    if (!matchesText(a, q)) return false;
    if (f.bounds === null) return true;
    const box = bboxOf(a.polygons);
    return box !== null && boundsIntersect(box, f.bounds);
  });
  return { points, areas };
}

/** Bounds enclosing everything given, for "fit to data". Null when there is nothing to fit. */
export function fitBounds(points: readonly MapPoint[], areas: readonly MapArea[]): Bounds | null {
  const boxes: Bounds[] = [];
  for (const p of points) boxes.push({ south: p.position[0], north: p.position[0], west: p.position[1], east: p.position[1] });
  for (const a of areas) { const b = bboxOf(a.polygons); if (b) boxes.push(b); }
  if (boxes.length === 0) return null;
  return boxes.reduce((acc, b) => ({ south: Math.min(acc.south, b.south), north: Math.max(acc.north, b.north), west: Math.min(acc.west, b.west), east: Math.max(acc.east, b.east) }));
}
