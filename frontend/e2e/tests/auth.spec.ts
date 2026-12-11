import { expect, test } from "@playwright/test";
import { NEEDS_SUPER, SUPER, SITE_ORIGIN, hasSuper, signIn } from "./helpers";

test("an anonymous visitor is sent to the sign-in page, wherever they were going", async ({ page }) => {
  await page.goto("/entries/enter");
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("a wrong password shows the same generic message and does not sign in", async ({ page }) => {
  await signIn(page, "nobody@example.test", "definitely-not-the-password-1");
  await expect(page.getByText("Invalid credentials")).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
});

test("a super administrator can sign in, sees the navigation, and can sign out again", async ({ page }) => {
  test.skip(!hasSuper, NEEDS_SUPER);
  await signIn(page, SUPER.email, SUPER.password);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/admin/users");                                    // the session is really gone
  await expect(page).toHaveURL(/\/login/);
});

test("B4: the session survives a reload through an HttpOnly cookie, and no token is kept in browser storage", async ({ page, context }) => {
  test.skip(!hasSuper, NEEDS_SUPER);
  await signIn(page, SUPER.email, SUPER.password);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  const cookie = (await context.cookies()).find((c) => c.name === "bpms_refresh");
  expect(cookie?.httpOnly).toBe(true);
  expect(cookie?.sameSite).toBe("Strict");
  expect(cookie?.path).toBe("/api/v1/auth");
  expect(await page.evaluate(() => document.cookie)).not.toContain("bpms_refresh");
  expect(await page.evaluate(() => JSON.stringify({ ...sessionStorage, ...localStorage }))).not.toMatch(/rt2\.|refresh/i);
  await page.reload();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
});

test("B4: a cross-site refresh (foreign Origin) is refused", async ({ request }) => {
  const res = await request.post("/api/v1/auth/refresh", { headers: { Origin: "https://evil.example", "X-BPMS-CSRF": "1" } });
  expect(res.status()).toBe(403);
  const ok = await request.post("/api/v1/auth/refresh", { headers: { Origin: SITE_ORIGIN, "X-BPMS-CSRF": "1" } });
  expect(ok.status()).toBe(401);                                       // trusted origin, but no session cookie
});
