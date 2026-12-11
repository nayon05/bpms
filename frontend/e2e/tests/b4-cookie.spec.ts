import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { NEEDS_SUPER, SUPER, apiLogin, bearer, csrf, hasSuper, signIn } from "./helpers";

// B4: real two-tab behaviour of the HttpOnly refresh cookie. Two pages of ONE browser context = two tabs sharing the cookie,
// the Web Lock and the BroadcastChannel. The expiry test needs an API started with a short ACCESS_TOKEN_EXPIRE_MINUTES
// (set E2E_ACCESS_TOKEN_MINUTES to that value, e.g. 1); it skips otherwise.
const ACCESS_MINUTES = Number(process.env.E2E_ACCESS_TOKEN_MINUTES ?? "0");
const NAV = { name: "Main" } as const;

async function signedInTab(context: BrowserContext): Promise<Page> {
  const page = await context.newPage();
  await signIn(page, SUPER.email, SUPER.password);
  await expect(page.getByRole("navigation", NAV)).toBeVisible();
  return page;
}

async function openTab(context: BrowserContext, path = "/"): Promise<Page> {
  const page = await context.newPage();
  await page.goto(path);
  return page;
}

const refreshes = (page: Page) => {
  const seen: number[] = [];
  page.on("response", (r) => { if (r.url().endsWith("/api/v1/auth/refresh")) seen.push(r.status()); });
  return seen;
};

test.describe("B4 refresh cookie in two real tabs", () => {
  test.skip(!hasSuper, NEEDS_SUPER);

  test("a second tab restores the session from the shared cookie, and simultaneous refreshes never trip reuse detection", async ({ context }) => {
    const a = await signedInTab(context);
    const b = await openTab(context);
    await expect(b.getByRole("navigation", NAV)).toBeVisible();
    const sa = refreshes(a);
    const sb = refreshes(b);
    for (let round = 0; round < 5; round++) {
      // Both tabs boot at the same moment: each must refresh (no access token after a reload). Without the cross-tab lock
      // the second would present the token the first just rotated, and the server would revoke the whole session.
      await Promise.all([a.reload(), b.reload()]);
      await expect(a.getByRole("navigation", NAV)).toBeVisible();
      await expect(b.getByRole("navigation", NAV)).toBeVisible();
    }
    expect([...sa, ...sb].length).toBeGreaterThanOrEqual(10);
    expect([...sa, ...sb].every((s) => s === 200)).toBe(true);
  });

  test("signing out in one tab signs the other tab out too", async ({ context }) => {
    const a = await signedInTab(context);
    const b = await openTab(context);
    await expect(b.getByRole("navigation", NAV)).toBeVisible();
    await a.getByRole("button", { name: "Sign out" }).click();
    await expect(a).toHaveURL(/\/login/);
    await expect(b).toHaveURL(/\/login/);
    await expect(b.getByText("You were signed out in another tab or window")).toBeVisible();
    expect((await context.cookies()).find((c) => c.name === "bpms_refresh")).toBeUndefined();
  });

  // The lock is taken directly (no request in flight), so these two tests isolate the LOCK behaviour. A tab closed while its
  // refresh request is already at the server is a different case: the rotated cookie can be lost and reuse detection then
  // ends the session (fail safe; see docs/reports/b4-refresh-cookie.md, "Browser verification").
  const holdLockForever = (page: Page) => page.evaluate(() => {
    void navigator.locks.request("bpms-auth-refresh", () => new Promise<void>(() => undefined));
  });

  test("a tab that closes while holding the refresh lock does not block the other tab", async ({ context }) => {
    const a = await signedInTab(context);
    await holdLockForever(a);
    const b = await context.newPage();
    const unauthenticated = b.waitForResponse((r) => r.url().endsWith("/api/v1/auth/me") && r.status() === 401);
    void b.goto("/");
    await unauthenticated;                                             // B now needs a refresh and asks for the lock
    await b.waitForTimeout(1_000);
    expect(await b.evaluate(async () => (await navigator.locks.query()).pending?.length ?? 0)).toBeGreaterThan(0);
    await expect(b.getByRole("navigation", NAV)).toBeHidden();         // really queued behind A
    await a.close();                                                   // the browser releases A's lock
    await expect(b.getByRole("navigation", NAV)).toBeVisible({ timeout: 5_000 });
  });

  test("a tab that hangs holding the lock forever does not make the other tab wait forever", async ({ context }) => {
    test.setTimeout(60_000);
    const a = await signedInTab(context);
    await holdLockForever(a);
    const started = Date.now();
    const b = await openTab(context);
    await expect(b).toHaveURL(/\/login/, { timeout: 25_000 });          // gives up after the 15 s lock timeout
    expect(Date.now() - started).toBeGreaterThanOrEqual(14_000);
    expect(Date.now() - started).toBeLessThan(25_000);
  });

  test("a refresh that never answers is abandoned, the lock is freed and the other tab proceeds (no endless wait)", async ({ context }) => {
    test.setTimeout(60_000);
    const a = await signedInTab(context);
    let held = false;
    await a.route("**/api/v1/auth/refresh", () => { held = true; });   // A's refresh hangs; the client aborts it after 10 s
    void a.reload();
    await expect.poll(() => held).toBe(true);
    const started = Date.now();
    const b = await openTab(context);
    await expect(b.getByRole("navigation", NAV)).toBeVisible({ timeout: 20_000 });
    expect(Date.now() - started).toBeLessThan(20_000);
    await a.unroute("**/api/v1/auth/refresh");
    await a.reload();                                                  // A recovers once the server answers again
    await expect(a.getByRole("navigation", NAV)).toBeVisible();
  });

  test("when the session expires in one tab, every tab is sent to sign-in with the reason", async ({ context, request }) => {
    test.skip(ACCESS_MINUTES <= 0 || ACCESS_MINUTES > 2, "start the API with ACCESS_TOKEN_EXPIRE_MINUTES=1 and set E2E_ACCESS_TOKEN_MINUTES=1");
    test.setTimeout(ACCESS_MINUTES * 60_000 + 60_000);
    const a = await signedInTab(context);
    const b = await openTab(context);
    await expect(b.getByRole("navigation", NAV)).toBeVisible();
    // End the browser's session ON THE SERVER, from a separate API session (as from another device), then let the
    // browser's access tokens run out: the next refresh is refused and the tab that notices tells the other one.
    const token = await apiLogin(request, SUPER.email, SUPER.password); // its own session; the request context keeps its cookie
    const ended = await request.post("/api/v1/auth/sessions/revoke-others", { headers: { ...csrf, ...bearer(token) } });
    expect(ended.status()).toBe(200);
    expect(((await ended.json()) as { revoked: number }).revoked).toBeGreaterThanOrEqual(1);
    await a.waitForTimeout(ACCESS_MINUTES * 60_000 + 7_000);           // past expiry + the server's 5 s clock leeway
    await a.getByRole("link", { name: /^Profile/ }).click();          // in-app navigation: its API calls meet the dead session
    await expect(a).toHaveURL(/\/login/);
    await expect(a.getByText("Your session has expired")).toBeVisible();
    await expect(b).toHaveURL(/\/login/);
    await expect(b.getByText("Your session has expired")).toBeVisible();
  });

  test("a pre-B4 refresh token left in the browser is removed, never accepted, and the person is asked to sign in", async ({ context }) => {
    const legacy = "A".repeat(64);                                     // the pre-B4 shape: no rt2. prefix
    await context.addInitScript((t) => { if (!sessionStorage.getItem("b4-seeded")) { sessionStorage.setItem("bpms.refresh", t); sessionStorage.setItem("b4-seeded", "1"); } }, legacy);
    const base = new URL(process.env.E2E_BASE_URL ?? "http://localhost:8080");
    await context.addCookies([{ name: "bpms_refresh", value: legacy, domain: base.hostname, path: "/api/v1/auth", httpOnly: true, sameSite: "Strict" }]);
    const page = await context.newPage();
    const statuses = refreshes(page);
    await page.goto("/");
    await expect(page).toHaveURL(/\/login/);
    await expect(page.getByText("Sign-in has been upgraded for security")).toBeVisible();
    expect(await page.evaluate(() => sessionStorage.getItem("bpms.refresh"))).toBeNull();
    expect(statuses).toContain(401);
    expect((await context.cookies()).find((c) => c.name === "bpms_refresh")).toBeUndefined();   // cleared by the 401
  });
});
