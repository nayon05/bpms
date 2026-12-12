// Pure rules for the Zone / PBS / Grid / Feeder filters shared by Entry review and Reports (REP-2 R-2).
// UI hints only: the server scopes every list it returns and every filter it accepts (an id outside the account's scope is 404),
// so nothing chosen here can widen what an account reads.
import type { ScopeKind } from "./permissions.ts";
import type { QueryValue } from "./query.ts";

export interface Place { zoneId: number | null; pbsId: number | null; gridId: number | null; feederId: number | null }
export const NO_PLACE: Place = { zoneId: null, pbsId: null, gridId: null, feederId: null };

/** Zone is offered when the account can read PBS in more than one Zone: always for ALL scope; for a GRANTED report viewer only
 *  when its granted PBS lie in several Zones; never for a PBS account (it has one Zone). */
export function showZoneFilter(scope: ScopeKind | undefined, pbsZoneIds: readonly number[]): boolean {
  if (scope === "ALL") return true;
  if (scope === "GRANTED") return new Set(pbsZoneIds).size > 1;
  return false;
}

/** A new Zone clears the PBS (it may belong to another Zone). */
export function withZone(p: Place, zoneId: number | null): Place {
  return { ...p, zoneId, pbsId: null };
}

/** A new Grid drops a chosen feeder that is not on it. */
export function withGrid(p: Place, gridId: number | null, feederGrid: (feederId: number) => number | undefined): Place {
  const keep = gridId === null || p.feederId === null || feederGrid(p.feederId) === gridId;
  return { ...p, gridId, feederId: keep ? p.feederId : null };
}

export function isEmptyPlace(p: Place): boolean {
  return p.zoneId === null && p.pbsId === null && p.gridId === null && p.feederId === null;
}

/** The query parameters every filtered list and report takes. */
export function placeQuery(p: Place): Record<string, QueryValue> {
  return { zone_id: p.zoneId, pbs_id: p.pbsId, grid_id: p.gridId, feeder_id: p.feederId };
}

const KEYS: Record<keyof Place, string> = { zoneId: "zone", pbsId: "pbs", gridId: "grid", feederId: "feeder" };

/** A positive integer id from a URL value; anything else is ignored (null). */
export function idParam(raw: string | null): number | null {
  return raw !== null && /^[1-9]\d{0,17}$/.test(raw) ? Number(raw) : null;
}

export function readPlace(params: URLSearchParams): Place {
  return {
    zoneId: idParam(params.get(KEYS.zoneId)), pbsId: idParam(params.get(KEYS.pbsId)),
    gridId: idParam(params.get(KEYS.gridId)), feederId: idParam(params.get(KEYS.feederId)),
  };
}

/** Writes the place into a copy of `params` (empty filters are removed, so a clean URL means no filter). */
export function writePlace(params: URLSearchParams, p: Place): URLSearchParams {
  const next = new URLSearchParams(params);
  for (const [field, key] of Object.entries(KEYS) as [keyof Place, string][]) {
    const v = p[field];
    if (v === null) next.delete(key); else next.set(key, String(v));
  }
  return next;
}
