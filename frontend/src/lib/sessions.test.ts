import assert from "node:assert/strict";
import { test } from "node:test";
import type { SessionInfo } from "../api/types.ts";
import { arrangeSessions, describeUserAgent, otherSessionCount } from "./sessions.ts";

const s = (id: string, last: string): SessionInfo => ({
  id, signed_in_at: "2026-11-01T00:00:00Z", last_active_at: last, expires_at: "2026-12-01T00:00:00Z", ip_address: "10.0.0.1", user_agent: null,
});

test("user agents become short labels; unknown stays unknown", () => {
  assert.equal(describeUserAgent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"), "Chrome on Windows");
  assert.equal(describeUserAgent("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 Edg/130.0"), "Edge on Windows");
  assert.equal(describeUserAgent("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605 Version/17 Safari/605"), "Safari on macOS");
  assert.equal(describeUserAgent("Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0"), "Firefox on Linux");
  assert.equal(describeUserAgent("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit Mobile Safari/604"), "Safari on iOS");
  assert.equal(describeUserAgent("curl/8.0"), "Unknown device");
  assert.equal(describeUserAgent(null), "Unknown device");
  assert.equal(describeUserAgent("   "), "Unknown device");
});

test("the current session comes first, the rest by recent activity", () => {
  const rows = arrangeSessions([s("a", "2026-11-26T10:00:00Z"), s("b", "2026-11-26T12:00:00Z"), s("c", "2026-11-26T08:00:00Z")], "c");
  assert.deepEqual(rows.map((r) => r.id), ["c", "b", "a"]);
  assert.deepEqual(rows.map((r) => r.current), [true, false, false]);
  assert.equal(otherSessionCount(rows), 2);
});

test("without a known current session nothing is marked current and input is not mutated", () => {
  const input = [s("a", "2026-11-26T10:00:00Z"), s("b", "2026-11-26T12:00:00Z")];
  const rows = arrangeSessions(input, null);
  assert.deepEqual(rows.map((r) => r.id), ["b", "a"]);
  assert.ok(rows.every((r) => !r.current));
  assert.deepEqual(input.map((x) => x.id), ["a", "b"]);
});
