import { expect, test } from "@playwright/test";

test.describe("the API refuses anonymous callers", () => {
  for (const path of ["/api/v1/zones", "/api/v1/users", "/api/v1/audit-logs", "/api/v1/entries", "/api/v1/forecasting/models", "/api/v1/meta"]) {
    test(`GET ${path} is 401 without a token`, async ({ request }) => {
      const res = await request.get(path);
      expect(res.status()).toBe(401);
      const body = (await res.json()) as { error?: { code?: string } };
      expect(body.error?.code).toBeTruthy();                             // the common error envelope, not a framework default page
    });
  }
});

test("a garbage bearer token is refused, not treated as anonymous-but-allowed", async ({ request }) => {
  const res = await request.get("/api/v1/zones", { headers: { Authorization: "Bearer not-a-real-token" } });
  expect(res.status()).toBe(401);
});

// Only meaningful when the app is served by the compose stack's nginx (frontend/nginx/security-headers.conf).
test("the static app is served with the security headers", async ({ request }) => {
  test.skip(process.env.E2E_EXPECT_NGINX_HEADERS !== "1", "set E2E_EXPECT_NGINX_HEADERS=1 when testing the compose stack");
  const res = await request.get("/");
  const h = res.headers();
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(h["referrer-policy"]).toBe("strict-origin-when-cross-origin");
  expect(h["x-frame-options"]).toBe("DENY");
  expect(h["content-security-policy-report-only"] ?? h["content-security-policy"]).toContain("frame-ancestors 'none'");
});
