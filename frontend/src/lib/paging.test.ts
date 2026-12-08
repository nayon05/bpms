import assert from "node:assert/strict";
import { test } from "node:test";
import { clampOffset, currentPage, offsetForPage, pageCount, rangeLabel, readPaging, writePaging } from "./paging.ts";

test("page math", () => {
  assert.equal(pageCount(0, 25), 1);
  assert.equal(pageCount(25, 25), 1);
  assert.equal(pageCount(26, 25), 2);
  assert.equal(currentPage(0, 25), 1);
  assert.equal(currentPage(50, 25), 3);
  assert.equal(offsetForPage(3, 25), 50);
  assert.equal(offsetForPage(0, 25), 0);          // pages are 1-based; nonsense input stays valid
  assert.equal(offsetForPage(-4, 25), 0);
});

test("offset is clamped back onto a real page after the total shrinks", () => {
  assert.equal(clampOffset(50, 26, 25), 25);      // 26 rows -> last page starts at 25
  assert.equal(clampOffset(50, 0, 25), 0);
  assert.equal(clampOffset(10, 100, 25), 10);
});

test("range label", () => {
  assert.equal(rangeLabel(25, 25, 120), "26\u201350 of 120");
  assert.equal(rangeLabel(0, 0, 0), "No results");
  assert.equal(rangeLabel(100, 20, 120), "101\u2013120 of 120");
});

test("URL round trip omits defaults and rejects junk", () => {
  const p = new URLSearchParams("zone=3&limit=abc&offset=-5");
  assert.deepEqual(readPaging(p), { limit: 25, offset: 0 });
  assert.deepEqual(readPaging(new URLSearchParams("limit=500")), { limit: 200, offset: 0 });   // server maximum
  assert.deepEqual(readPaging(new URLSearchParams("limit=0")), { limit: 1, offset: 0 });
  const written = writePaging(new URLSearchParams("zone=3"), { limit: 50, offset: 100 });
  assert.equal(written.toString(), "zone=3&limit=50&offset=100");
  assert.equal(writePaging(written, { limit: 25, offset: 0 }).toString(), "zone=3");
  assert.equal(new URLSearchParams("zone=3").toString(), "zone=3");                                // input not mutated
});
