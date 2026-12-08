// Client-side geography validation (UX only: PostGIS re-validates everything, including ST_IsValid).
export interface LatLonOk { ok: true; latitude: number | null; longitude: number | null }
export interface LatLonBad { ok: false; errors: { latitude?: string; longitude?: string } }

function coord(text: string, min: number, max: number, name: string): number | string {
  if (!/^-?\d+(\.\d+)?$/.test(text)) return `${name} must be a number`;
  const n = Number(text);
  return n < min || n > max ? `${name} must be between ${min} and ${max}` : n;
}

/** Both empty = no location (allowed: geography stays null until verified). One without the other is an error. */
export function validateLatLon(latText: string, lonText: string): LatLonOk | LatLonBad {
  const la = latText.trim();
  const lo = lonText.trim();
  if (la === "" && lo === "") return { ok: true, latitude: null, longitude: null };
  const errors: LatLonBad["errors"] = {};
  if (la === "") errors.latitude = "Provide both latitude and longitude, or neither";
  if (lo === "") errors.longitude = "Provide both latitude and longitude, or neither";
  const lat = la === "" ? null : coord(la, -90, 90, "Latitude");
  const lon = lo === "" ? null : coord(lo, -180, 180, "Longitude");
  if (typeof lat === "string") errors.latitude = lat;
  if (typeof lon === "string") errors.longitude = lon;
  if (errors.latitude || errors.longitude) return { ok: false, errors };
  return { ok: true, latitude: lat as number, longitude: lon as number };
}

export interface GeoJsonOk { ok: true; value: { type: "Polygon" | "MultiPolygon"; coordinates: unknown } | null }
export interface GeoJsonBad { ok: false; error: string }

function validRing(ring: unknown): string | null {
  if (!Array.isArray(ring) || ring.length < 4) return "Each ring needs at least 4 positions";
  for (const p of ring) {
    if (!Array.isArray(p) || p.length < 2 || typeof p[0] !== "number" || typeof p[1] !== "number") return "Positions must be [longitude, latitude]";
    if (p[0] < -180 || p[0] > 180 || p[1] < -90 || p[1] > 90) return "Positions must be within longitude ±180 and latitude ±90";
  }
  const first = ring[0] as number[];
  const last = ring[ring.length - 1] as number[];
  return first[0] === last[0] && first[1] === last[1] ? null : "Each ring must be closed (first and last position equal)";
}

/** Empty text = no boundary. Accepts a GeoJSON Polygon or MultiPolygon geometry object (not a Feature). */
export function parseGeoJsonPolygon(text: string): GeoJsonOk | GeoJsonBad {
  const t = text.trim();
  if (t === "") return { ok: true, value: null };
  let parsed: unknown;
  try {
    parsed = JSON.parse(t);
  } catch {
    return { ok: false, error: "This is not valid JSON" };
  }
  const g = parsed as { type?: unknown; coordinates?: unknown } | null;
  if (!g || (g.type !== "Polygon" && g.type !== "MultiPolygon")) return { ok: false, error: "Use a GeoJSON geometry of type Polygon or MultiPolygon" };
  const polygons = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
  if (!Array.isArray(polygons) || polygons.length === 0) return { ok: false, error: "Coordinates are missing" };
  for (const poly of polygons) {
    if (!Array.isArray(poly) || poly.length === 0) return { ok: false, error: "A polygon needs at least one ring" };
    for (const ring of poly) {
      const err = validRing(ring);
      if (err) return { ok: false, error: err };
    }
  }
  return { ok: true, value: { type: g.type, coordinates: g.coordinates } };
}
