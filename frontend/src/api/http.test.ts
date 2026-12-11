import assert from "node:assert/strict";
import { test } from "node:test";
import { AUTH_CSRF } from "../contract/generated.ts";
import { createCrossTabAuth, type CrossTabAuth } from "./authSync.ts";
import { ApiError, createHttp, memoryTokenStore, type TokenStore } from "./http.ts";

interface Call { url: string; method: string; headers: Record<string, string>; body: unknown; credentials: RequestCredentials | undefined; signal: AbortSignal | undefined }
type Handler = (call: Call) => Response | Promise<Response>;

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
// B4: the server answers with the access token only; the rotated refresh token travels in a Set-Cookie the code never sees.
const tokens = (t: { access: string }) =>
  json(200, { access_token: t.access, token_type: "bearer", expires_in: 900 });

function setup(handler: Handler, initial: { access?: string | null } = { access: "old" },
               extra: { crossTab?: CrossTabAuth; refreshTimeoutMs?: number } = {}) {
  const calls: Call[] = [];
  const store: TokenStore = memoryTokenStore();
  store.setAccess(initial.access ?? null);
  let lost = 0;
  const fetchImpl = (async (url: string | URL | Request, init?: RequestInit) => {
    const call: Call = {
      url: String(url), method: init?.method ?? "GET",
      headers: (init?.headers ?? {}) as Record<string, string>,
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
      credentials: init?.credentials, signal: init?.signal ?? undefined,
    };
    calls.push(call);
    return handler(call);
  }) as typeof fetch;
  const http = createHttp({ baseUrl: "https://api.test/api/v1/", tokens: store, fetchImpl, onAuthLost: () => { lost++; }, ...extra });
  return { http, calls, store, lost: () => lost };
}

test("attaches bearer token, JSON body and query string; omits auth when asked", async () => {
  const { http, calls } = setup(() => json(200, { ok: true }));
  await http.request("POST", "/zones", { body: { code: "Z1" }, query: { limit: 5 } });
  await http.request("POST", "/auth/login", { body: { email: "a" }, auth: false });
  assert.equal(calls[0]?.url, "https://api.test/api/v1/zones?limit=5");        // trailing slash on baseUrl handled
  assert.equal(calls[0]?.headers["Authorization"], "Bearer old");
  assert.equal(calls[0]?.headers["Content-Type"], "application/json");
  assert.deepEqual(calls[0]?.body, { code: "Z1" });
  assert.equal(calls[1]?.headers["Authorization"], undefined);
});

test("backend error envelopes become ApiError with code, message, request id and details", async () => {
  const { http } = setup(() => json(422, { error: { code: "validation_error", message: "Invalid request", request_id: "abc123", details: [{ loc: ["body", "x"], msg: "bad" }] } }));
  await assert.rejects(http.request("GET", "/x"), (e: unknown) => {
    assert.ok(e instanceof ApiError);
    assert.equal(e.status, 422);
    assert.equal(e.code, "validation_error");
    assert.equal(e.message, "Invalid request");
    assert.equal(e.requestId, "abc123");
    assert.deepEqual(e.details, [{ loc: ["body", "x"], msg: "bad" }]);
    return true;
  });
});

test("non-JSON error bodies still produce a usable ApiError", async () => {
  const { http } = setup(() => new Response("<html>Bad gateway</html>", { status: 502, statusText: "Bad Gateway" }));
  await assert.rejects(http.request("GET", "/x"), (e: unknown) => e instanceof ApiError && e.status === 502 && e.code === "http_error");
});

test("204 responses resolve to undefined", async () => {
  const { http } = setup(() => new Response(null, { status: 204 }));
  assert.equal(await http.request<void>("DELETE", "/zones/1"), undefined);
});

test("a 401 triggers ONE cookie refresh (CSRF header, same-origin credentials, no body) and retries the request", async () => {
  const { http, calls, store } = setup((c) => {
    if (c.url.endsWith("/auth/refresh")) return tokens({ access: "new" });
    return c.headers["Authorization"] === "Bearer new" ? json(200, { v: 1 }) : json(401, { error: { code: "unauthorized", message: "Invalid or expired token" } });
  });
  assert.deepEqual(await http.request("GET", "/me"), { v: 1 });
  assert.equal(store.getAccess(), "new");
  const refresh = calls.find((c) => c.url.endsWith("/auth/refresh"));
  assert.equal(refresh?.body, undefined);                                      // the token is the HttpOnly cookie, never a body
  assert.equal(refresh?.headers[AUTH_CSRF.header], AUTH_CSRF.value);
  assert.equal(refresh?.credentials, "same-origin");
  assert.equal(refresh?.headers["Authorization"], undefined);                  // never send the stale access token to refresh
  assert.equal(calls.length, 3);
});

test("ordinary requests carry no credentials and no CSRF header; cookie requests carry both", async () => {
  const { http, calls } = setup(() => json(200, { ok: true }));
  await http.request("GET", "/zones");
  await http.request("POST", "/auth/login", { body: { email: "a" }, auth: false, cookie: true });
  assert.equal(calls[0]?.credentials, "omit");
  assert.equal(calls[0]?.headers[AUTH_CSRF.header], undefined);
  assert.equal(calls[1]?.credentials, "same-origin");
  assert.equal(calls[1]?.headers[AUTH_CSRF.header], AUTH_CSRF.value);
});

test("the session holds only an access token: a refresh token in a response is never kept", async () => {
  const { http, store } = setup(() => json(200, {}), { access: null });
  http.setSession({ access_token: "a1", token_type: "bearer", expires_in: 900, ...({ refresh_token: "leak" } as object) });
  assert.equal(store.getAccess(), "a1");
  assert.deepEqual(Object.keys(store).sort(), ["getAccess", "setAccess"]);
});

test("concurrent 401s share a single refresh (rotating tokens would otherwise look like reuse)", async () => {
  let refreshCalls = 0;
  const { http } = setup(async (c) => {
    if (c.url.endsWith("/auth/refresh")) {
      refreshCalls++;
      await new Promise((r) => setTimeout(r, 10));
      return tokens({ access: "new" });
    }
    return c.headers["Authorization"] === "Bearer new" ? json(200, { path: c.url }) : json(401, { error: { code: "unauthorized", message: "expired" } });
  });
  const [a, b, c] = await Promise.all([http.request("GET", "/a"), http.request("GET", "/b"), http.request("GET", "/c")]);
  assert.equal(refreshCalls, 1);
  assert.ok(a && b && c);
});

test("a denied refresh clears the session, signals auth loss and surfaces the 401", async () => {
  const { http, store, lost } = setup((c) => c.url.endsWith("/auth/refresh")
    ? json(401, { error: { code: "unauthorized", message: "Invalid refresh token" } })
    : json(401, { error: { code: "unauthorized", message: "Invalid or expired token" } }));
  await assert.rejects(http.request("GET", "/me"), (e: unknown) => e instanceof ApiError && e.status === 401);
  assert.equal(store.getAccess(), null);
  assert.equal(lost(), 1);
});

test("without a session cookie (anonymous visitor or legacy session) the 401 ends the session", async () => {
  const { http, lost, calls } = setup(() => json(401, { error: { code: "unauthorized", message: "Not authenticated" } }), { access: null });
  await assert.rejects(http.request("GET", "/me"), (e: unknown) => e instanceof ApiError && e.status === 401);
  assert.equal(calls.filter((c) => c.url.endsWith("/auth/refresh")).length, 1);   // asked the server once (only it sees the cookie)
  assert.equal(lost(), 1);
});

test("an unreachable or failing refresh endpoint does NOT log the user out", async () => {
  for (const refreshReply of [() => { throw new TypeError("fetch failed"); }, () => json(503, { error: { code: "x", message: "down" } })]) {
    const { http, store, lost } = setup((c) => c.url.endsWith("/auth/refresh") ? refreshReply() : json(401, { error: { code: "unauthorized", message: "expired" } }));
    await assert.rejects(http.request("GET", "/me"), (e: unknown) => e instanceof ApiError && e.status === 0 && e.code === "network_error");
    assert.equal(store.getAccess(), "old");
    assert.equal(lost(), 0);
  }
});

test("network failures become ApiError(0, network_error); aborts are re-thrown untouched", async () => {
  const net = setup(() => { throw new TypeError("fetch failed"); });
  await assert.rejects(net.http.request("GET", "/x"), (e: unknown) => e instanceof ApiError && e.status === 0 && e.code === "network_error");
  const abort = setup(() => { throw new DOMException("aborted", "AbortError"); });
  await assert.rejects(abort.http.request("GET", "/x"), (e: unknown) => e instanceof DOMException && e.name === "AbortError");
});

test("a request is retried at most once after a refresh (no loops)", async () => {
  const { http, calls } = setup((c) => c.url.endsWith("/auth/refresh") ? tokens({ access: "new" }) : json(401, { error: { code: "unauthorized", message: "still no" } }));
  await assert.rejects(http.request("GET", "/me"), (e: unknown) => e instanceof ApiError && e.status === 401);
  assert.equal(calls.filter((c) => c.url.endsWith("/me")).length, 2);
});

test("download sends the bearer token, asks for any type, and returns the blob with the server's file name", async () => {
  const { http, calls } = setup(() => new Response(new Uint8Array([1, 2, 3]), {
    status: 200, headers: { "Content-Type": "application/pdf", "Content-Disposition": 'attachment; filename="bpms-pbs-daily-2026-01-01-2026-01-02.pdf"' },
  }));
  const file = await http.download("/reports/export", { query: { entity: "pbs", format: "pdf" } });
  assert.equal(calls[0]?.headers["Authorization"], "Bearer old");
  assert.equal(calls[0]?.headers["Accept"], "*/*");
  assert.match(calls[0]?.url ?? "", /\/reports\/export\?entity=pbs&format=pdf$/);
  assert.equal(file.filename, "bpms-pbs-daily-2026-01-01-2026-01-02.pdf");
  assert.equal(file.blob.size, 3);
});

test("download maps a server error to ApiError and refreshes once on 401 like any request", async () => {
  let n = 0;
  const { http, calls } = setup((c) => {
    if (c.url.endsWith("/auth/refresh")) return tokens({ access: "new" });
    n += 1;
    return n === 1 ? json(401, { error: { code: "unauthorized", message: "expired" } })
      : json(422, { error: { code: "invalid", message: "This export would have 30000 rows", request_id: "rid1" } });
  });
  await assert.rejects(() => http.download("/reports/export"), (e: unknown) =>
    e instanceof ApiError && e.status === 422 && /30000 rows/.test(e.message));
  assert.equal(calls.filter((c) => c.url.endsWith("/auth/refresh")).length, 1);
});

test("only a plain file name from Content-Disposition is trusted", async () => {
  const { filenameFromDisposition: f } = await import("./http.ts");
  assert.equal(f('attachment; filename="a.xlsx"'), "a.xlsx");
  assert.equal(f("attachment; filename=b.pdf"), "b.pdf");
  assert.equal(f('attachment; filename="../etc/passwd"'), null);
  assert.equal(f('attachment; filename="..\\\\evil.pdf"'), null);
  assert.equal(f(null), null);
  assert.equal(f("attachment"), null);
});

test("a refresh that never answers is abandoned after the timeout (it must not hold the cross-tab lock forever)", async () => {
  const { http, lost } = setup((c) => c.url.endsWith("/auth/refresh")
    ? new Promise<Response>((_resolve, reject) => c.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))))
    : json(401, { error: { code: "unauthorized", message: "expired" } }), { access: "old" }, { refreshTimeoutMs: 20 });
  await assert.rejects(http.request("GET", "/me"), (e: unknown) => e instanceof ApiError && e.code === "network_error");
  assert.equal(lost(), 0);                                                     // unreachable, not signed out
});

test("refreshes run inside the cross-tab lock, and a lock that cannot be obtained in time is not a sign-out", async () => {
  let inside = 0;
  const granted: CrossTabAuth = { ...createCrossTabAuth(), withRefreshLock: async (fn) => { inside++; return fn(); } };
  const ok = setup((c) => c.url.endsWith("/auth/refresh") ? tokens({ access: "new" })
    : c.headers["Authorization"] === "Bearer new" ? json(200, {}) : json(401, { error: { code: "unauthorized", message: "x" } }),
  { access: "old" }, { crossTab: granted });
  await ok.http.request("GET", "/me");
  assert.equal(inside, 1);

  const stuck: CrossTabAuth = { ...createCrossTabAuth(), withRefreshLock: async () => "lock_timeout" as const };
  const t = setup(() => json(401, { error: { code: "unauthorized", message: "x" } }), { access: "old" }, { crossTab: stuck });
  await assert.rejects(t.http.request("GET", "/me"), (e: unknown) => e instanceof ApiError && e.code === "network_error");
  assert.equal(t.calls.filter((c) => c.url.endsWith("/auth/refresh")).length, 0);
  assert.equal(t.lost(), 0);
});
