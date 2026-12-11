import { expect, type APIRequestContext, type Page } from "@playwright/test";

// Credentials come from the environment; nothing is hard-coded and specs that need them skip when they are missing.
export const SUPER = { email: process.env.E2E_SUPER_EMAIL ?? "", password: process.env.E2E_SUPER_PASSWORD ?? "" };
export const hasSuper = SUPER.email !== "" && SUPER.password !== "";
export const NEEDS_SUPER = "set E2E_SUPER_EMAIL and E2E_SUPER_PASSWORD (a super administrator) to run this flow";

export async function signIn(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

// B4: the cookie endpoints (login, refresh, logout, sessions/current, sessions/revoke-others) need the CSRF header and an
// Origin the API trusts (CSRF_TRUSTED_ORIGINS must list the site under test, e.g. http://localhost:8080 for the stack).
export const SITE_ORIGIN = new URL(process.env.E2E_BASE_URL ?? "http://localhost:8080").origin;
export const csrf = { Origin: SITE_ORIGIN, "X-BPMS-CSRF": "1" };

export async function apiLogin(request: APIRequestContext, email: string, password: string): Promise<string> {
  const res = await request.post("/api/v1/auth/login", { data: { email, password }, headers: csrf });
  expect(res.status(), "API sign-in").toBe(200);
  const body = (await res.json()) as { access_token: string };
  return body.access_token;
}

export const bearer = (token: string) => ({ Authorization: `Bearer ${token}` });
export const uniqueEmail = (prefix: string) => `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.test`;
