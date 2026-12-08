import assert from "node:assert/strict";
import { test } from "node:test";
import { budgetReport, initialAssetPaths } from "./bundle.ts";

const vite = `<!doctype html><html><head>
<meta charset="UTF-8" />
<script type="module" crossorigin src="/assets/index-AbC123.js"></script>
<link rel="modulepreload" crossorigin href="/assets/vendor-react-9f8e.js">
<link rel="stylesheet" crossorigin href="/assets/index-77aa.css">
</head><body><div id="root"></div></body></html>`;

test("reads the scripts, modulepreloads and stylesheets Vite puts in index.html", () => {
  assert.deepEqual(initialAssetPaths(vite), ["assets/index-AbC123.js", "assets/vendor-react-9f8e.js", "assets/index-77aa.css"]);
});

test("external, protocol-relative and data URLs are not part of our bundle", () => {
  const html = `<script src="https://cdn.example.com/x.js"></script><script src="//cdn.example.com/y.js"></script>
    <link rel="stylesheet" href="https://fonts.example.com/f.css"><script src="data:text/javascript,1"></script><script src="/assets/a.js"></script>`;
  assert.deepEqual(initialAssetPaths(html), ["assets/a.js"]);
});

test("query strings, hashes, ./ prefixes, single quotes and duplicates are normalised", () => {
  const html = `<script src='./assets/a.js?v=3'></script><script src="/assets/a.js#x"></script><link rel="modulepreload" href="assets/b.js">`;
  assert.deepEqual(initialAssetPaths(html), ["assets/a.js", "assets/b.js"]);
});

test("only stylesheet and modulepreload links count; icons, prefetch and inline scripts do not", () => {
  const html = `<link rel="icon" href="/favicon.ico"><link rel="prefetch" href="/assets/lazy.js"><link rel="preload" as="font" href="/f.woff2">
    <script>console.log(1)</script><link rel="stylesheet preload" href="/assets/s.css">`;
  assert.deepEqual(initialAssetPaths(html), ["assets/s.css"]);
});

test("a page with no assets yields nothing", () => {
  assert.deepEqual(initialAssetPaths("<html></html>"), []);
});

test("budget: within, exactly at, and over; largest asset listed first; units are kB of 1000 bytes", () => {
  const sizes = [{ path: "assets/small.css", gzipBytes: 10_000 }, { path: "assets/big.js", gzipBytes: 200_000 }];
  const within = budgetReport(sizes, 250);
  assert.equal(within.ok, true);
  assert.equal(within.totalKb, 210);
  assert.match(within.lines[0] ?? "", /big\.js/);
  assert.match(within.lines.at(-1) ?? "", /within budget/);
  assert.equal(budgetReport(sizes, 210).ok, true);
  const over = budgetReport(sizes, 209.9);
  assert.equal(over.ok, false);
  assert.match(over.lines.at(-1) ?? "", /OVER BUDGET/);
});

test("an empty bundle is within any budget (the CLI separately refuses to treat 'no assets' as success)", () => {
  assert.equal(budgetReport([], 250).ok, true);
});
