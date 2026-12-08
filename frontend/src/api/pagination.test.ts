import assert from "node:assert/strict";
import { test } from "node:test";
import { fetchAllPages } from "./pagination.ts";
import type { Page } from "./types.ts";

const source = (n: number) => async (offset: number, limit: number): Promise<Page<number>> => ({
  items: Array.from({ length: Math.max(0, Math.min(limit, n - offset)) }, (_, i) => offset + i), total: n, limit, offset,
});

test("loads every page in order", async () => {
  const r = await fetchAllPages(source(450), 200);
  assert.equal(r.items.length, 450);
  assert.deepEqual(r.items.slice(198, 203), [198, 199, 200, 201, 202]);
  assert.equal(r.total, 450);
  assert.equal(r.truncated, false);
});

test("exact multiples, empty sources and single pages", async () => {
  assert.equal((await fetchAllPages(source(400), 200)).items.length, 400);
  assert.deepEqual(await fetchAllPages(source(0), 200), { items: [], total: 0, truncated: false });
  assert.equal((await fetchAllPages(source(5), 200)).items.length, 5);
});

test("a page cap truncates loudly instead of silently dropping data", async () => {
  const r = await fetchAllPages(source(1000), 100, 3);
  assert.equal(r.items.length, 300);
  assert.equal(r.truncated, true);
  assert.equal(r.total, 1000);
});

test("stops if the server returns an empty page early (no infinite loop)", async () => {
  let calls = 0;
  const r = await fetchAllPages(async (offset, limit) => { calls++; return { items: [], total: 99, limit, offset }; });
  assert.equal(calls, 1);
  assert.equal(r.items.length, 0);
});
