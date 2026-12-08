// Pagination math and URL (de)serialisation. The API pages with limit/offset (limit 1..200).
export const MAX_LIMIT = 200;
export const DEFAULT_LIMIT = 25;

export interface Paging {
  limit: number;
  offset: number;
}

export function pageCount(total: number, limit: number): number {
  return limit > 0 ? Math.max(1, Math.ceil(total / limit)) : 1;
}

export function currentPage(offset: number, limit: number): number {
  return limit > 0 ? Math.floor(offset / limit) + 1 : 1;
}

export function offsetForPage(page: number, limit: number): number {
  return Math.max(0, (Math.max(1, Math.floor(page)) - 1) * limit);
}

/** Keep the offset on a real page after the total shrinks (e.g. after deleting the last row of the last page). */
export function clampOffset(offset: number, total: number, limit: number): number {
  if (total <= 0) return 0;
  const lastPageOffset = (pageCount(total, limit) - 1) * limit;
  return Math.max(0, Math.min(offset, lastPageOffset));
}

/** '26\u201350 of 120' (or 'No results'). */
export function rangeLabel(offset: number, shown: number, total: number): string {
  if (total === 0 || shown === 0) return "No results";
  return `${offset + 1}\u2013${offset + shown} of ${total}`;
}

function toInt(value: string | null, fallback: number): number {
  if (value === null || !/^\d+$/.test(value)) return fallback;
  return Number(value);
}

export function readPaging(params: URLSearchParams, defaults: Paging = { limit: DEFAULT_LIMIT, offset: 0 }): Paging {
  const limit = Math.min(Math.max(toInt(params.get("limit"), defaults.limit), 1), MAX_LIMIT);
  return { limit, offset: toInt(params.get("offset"), defaults.offset) };
}

/** Returns a NEW URLSearchParams; defaults are omitted to keep URLs short. */
export function writePaging(params: URLSearchParams, p: Paging, defaults: Paging = { limit: DEFAULT_LIMIT, offset: 0 }): URLSearchParams {
  const out = new URLSearchParams(params);
  if (p.limit === defaults.limit) out.delete("limit"); else out.set("limit", String(p.limit));
  if (p.offset === 0) out.delete("offset"); else out.set("offset", String(p.offset));
  return out;
}
