import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { NEEDS_SUPER, SUPER, hasSuper, signIn } from "./helpers";

// axe-core in a REAL browser, including colour contrast (which jsdom-based unit tests cannot check).
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

test("the sign-in page has no WCAG 2.1 A/AA violations", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([]);
});

test("the signed-in shell and the profile page have no WCAG 2.1 A/AA violations", async ({ page }) => {
  test.skip(!hasSuper, NEEDS_SUPER);
  await signIn(page, SUPER.email, SUPER.password);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  await page.goto("/profile");
  await expect(page.getByRole("heading", { name: "Profile" })).toBeVisible();
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([]);
});
