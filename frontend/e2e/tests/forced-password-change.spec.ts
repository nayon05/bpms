import { expect, test } from "@playwright/test";
import { NEEDS_SUPER, SUPER, apiLogin, bearer, hasSuper, signIn, uniqueEmail } from "./helpers";

// An administrator-created account holds a TEMPORARY password. The server must refuse everything except /auth/me and
// /auth/change-password until it is changed, and the UI must send the person to the profile page.
test("a new account must change its temporary password before anything else works", async ({ page, request }) => {
  test.skip(!hasSuper, NEEDS_SUPER);
  const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
  const pbs = (await (await request.get("/api/v1/pbs?limit=1", { headers: admin })).json()) as { items: { id: number }[] };
  test.skip(pbs.items.length === 0, "needs at least one PBS (run the demo seed)");

  const email = uniqueEmail("e2e-forced");
  const created = await request.post("/api/v1/users", {
    headers: admin, data: { email, full_name: "E2E forced change", role: "PBS_OPERATOR", pbs_id: pbs.items[0]?.id },
  });
  expect(created.status()).toBe(201);
  const account = (await created.json()) as { id: number; temporary_password: string; must_change_password: boolean };
  expect(account.must_change_password).toBe(true);

  try {
    // the server: everything but /auth/me is 403 password_change_required
    const token = await apiLogin(request, email, account.temporary_password);
    const me = await request.get("/api/v1/auth/me", { headers: bearer(token) });
    expect(me.status()).toBe(200);
    expect(((await me.json()) as { must_change_password: boolean }).must_change_password).toBe(true);
    const zones = await request.get("/api/v1/zones", { headers: bearer(token) });
    expect(zones.status()).toBe(403);
    expect(((await zones.json()) as { error: { code: string } }).error.code).toBe("password_change_required");

    // the UI: lands on the profile page with the notice and no navigation, and cannot be talked into any other page
    await signIn(page, email, account.temporary_password);
    await expect(page).toHaveURL(/\/profile/);
    await expect(page.getByText("Change your temporary password to continue")).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveCount(0);
    await page.goto("/entries/enter");
    await expect(page).toHaveURL(/\/profile/);
  } finally {
    await request.patch(`/api/v1/users/${account.id}`, { headers: admin, data: { is_active: false } });   // leave nothing usable behind
  }
});
