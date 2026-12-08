import { expect, test } from "@playwright/test";
import { NEEDS_SUPER, SUPER, hasSuper, signIn } from "./helpers";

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
