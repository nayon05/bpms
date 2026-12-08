import assert from "node:assert/strict";
import { test } from "node:test";
import { safeRedirect } from "./redirect.ts";

test("ordinary in-app paths, with query and hash, are kept", () => {
  for (const ok of ["/", "/reports", "/entries/enter?date=2026-03-01", "/forecast?pbs=5#top", "/admin/users"]) {
    assert.equal(safeRedirect(ok), ok);
  }
});

test("anything that could leave the app falls back", () => {
  const bad = [
    "//evil.example", "///evil.example", "/\\evil.example", "\\\\evil.example", "\\evil", "/a\\b",
    "http://evil.example", "https://evil.example", "javascript:alert(1)", "data:text/html,x", "mailto:a@b.c",
    "evil.example", "reports", "./reports", "../reports", "", " /reports",
    "/\t/evil.example", "/\n/evil.example", "/\r/evil.example", "/\u0000x", "/\u001fx", "/x\u001f", "/\u007fx",
  ];
  for (const b of bad) assert.equal(safeRedirect(b), "/", JSON.stringify(b));
});

test("the control-character boundary is exact: space is allowed, 0x1f and 0x7f are not", () => {
  assert.equal(safeRedirect("/a b"), "/a b");
  assert.equal(safeRedirect("/a\u001fb"), "/");
  assert.equal(safeRedirect("/a\u007fb"), "/");
  assert.equal(safeRedirect("/a~b"), "/a~b");
});

test("non-strings fall back, and the fallback is configurable", () => {
  for (const v of [undefined, null, 5, {}, [], true]) assert.equal(safeRedirect(v), "/");
  assert.equal(safeRedirect("//evil.example", "/forecast"), "/forecast");
  assert.equal(safeRedirect(undefined, "/profile"), "/profile");
});

test("the sign-in page navigates only through the validator", async () => {
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("../features/auth/LoginPage.tsx", import.meta.url), "utf8");
  assert.match(src, /navigate\(safeRedirect\(from\)/);
  assert.doesNotMatch(src, /navigate\(from/);
});
