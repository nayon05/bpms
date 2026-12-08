import type { Page } from "./types.ts";

export interface AllPages<T> {
  items: T[];
  total: number;
  /** True when maxPages stopped the loop before every item was loaded (the UI must say so). */
  truncated: boolean;
}

/** Load every page of a paginated endpoint (the API caps page size at 200). */
export async function fetchAllPages<T>(
  fetchPage: (offset: number, limit: number) => Promise<Page<T>>,
  pageSize = 200,
  maxPages = 50,
): Promise<AllPages<T>> {
  const items: T[] = [];
  let total = 0;
  for (let page = 0; page < maxPages; page++) {
    const res = await fetchPage(items.length, pageSize);
    total = res.total;
    items.push(...res.items);
    if (res.items.length === 0 || items.length >= res.total) return { items, total, truncated: false };
  }
  return { items, total, truncated: items.length < total };
}
