import AxeBuilder from "@axe-core/playwright";
import { randomBytes } from "node:crypto";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { NEEDS_SUPER, SUPER, apiLogin, bearer, hasSuper, signIn, uniqueEmail } from "./helpers";

// Role user manuals: Help in the sidebar opens the signed-in user's OWN manual, and nothing in a URL or API request can show
// another role's manual. Accounts made here are deactivated afterwards.

/** Random per run, so no credential is ever written in the repository. */
const randomSecret = (): string => `E2e-${randomBytes(18).toString("base64url")}`;
const NEW_PASSWORD = randomSecret();
const MANUAL_TITLES = [
  "Super Admin manual", "REB Admin manual", "REB Operator manual", "REB Report Viewer manual",
  "PBS Admin manual", "PBS Operator manual", "PBS Report Viewer manual",
];

/** A ready-to-use account of `role` (its temporary password already changed), or null when no PBS exists for a PBS role. */
async function account(request: APIRequestContext, admin: Record<string, string>, role: string): Promise<{ id: number; email: string } | null> {
  const pbs = (await (await request.get("/api/v1/pbs?limit=1", { headers: admin })).json()) as { items: { id: number }[] };
  const pbsId = pbs.items[0]?.id;
  if (role.startsWith("PBS_") && pbsId === undefined) return null;
  const email = uniqueEmail(`e2e-help-${role.toLowerCase()}`);
  const created = await request.post("/api/v1/users", {
    headers: admin, data: { email, full_name: `E2E help ${role}`, role, ...(role.startsWith("PBS_") ? { pbs_id: pbsId } : {}) },
  });
  expect(created.status(), await created.text()).toBe(201);
  const body = (await created.json()) as { id: number; temporary_password: string };
  const token = await apiLogin(request, email, body.temporary_password);
  const changed = await request.post("/api/v1/auth/change-password", {
    headers: bearer(token), data: { current_password: body.temporary_password, new_password: NEW_PASSWORD },
  });
  expect(changed.status(), await changed.text()).toBeLessThan(300);
  return { id: body.id, email };
}

test.describe("Help and role user manuals", () => {
  test.skip(!hasSuper, NEEDS_SUPER);

  test("each role sees only its own manual, from the sidebar, the URL and the API", async ({ page, request }) => {
    const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
    const made: number[] = [];
    try {
      for (const [role, title] of [["PBS_OPERATOR", "PBS Operator manual"], ["REB_REPORT_VIEWER", "REB Report Viewer manual"]] as const) {
        const acc = await account(request, admin, role);
        if (acc === null) { test.info().annotations.push({ type: "skipped-role", description: `${role}: needs a PBS` }); continue; }
        made.push(acc.id);

        // API: the manual follows the account, whatever the request says
        const token = await apiLogin(request, acc.email, NEW_PASSWORD);
        for (const url of ["/api/v1/help/manual", "/api/v1/help/manual?role=SUPER_ADMIN", "/api/v1/help/manual?file=super-admin.md"]) {
          const res = await request.get(url, { headers: { ...bearer(token), "X-Role": "SUPER_ADMIN" } });
          expect(res.status()).toBe(200);
          const text = await res.text();
          expect((JSON.parse(text) as { manual: { title: string } }).manual.title).toBe(title);
          for (const other of MANUAL_TITLES.filter((t) => t !== title)) expect(text).not.toContain(other);
        }
        expect((await request.get("/api/v1/help/manual/super-admin", { headers: bearer(token) })).status()).toBe(404);

        // UI: Help is the last item above the user area and opens this role's manual only
        await signIn(page, acc.email, NEW_PASSWORD);
        await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
        await page.getByRole("link", { name: "Help", exact: true }).click();
        await expect(page).toHaveURL(/\/help$/);
        await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
        await page.goto("/help?role=SUPER_ADMIN#super-admin");
        await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
        for (const other of MANUAL_TITLES.filter((t) => t !== title)) await expect(page.getByText(other, { exact: true })).toHaveCount(0);
        await page.getByRole("button", { name: "Sign out" }).click();
        await expect(page).toHaveURL(/\/login/);
      }
    } finally {
      for (const id of made) await request.patch(`/api/v1/users/${id}`, { headers: admin, data: { is_active: false } });
    }
  });

  test("Help works collapsed, on a phone, by keyboard, and passes axe (with colour contrast)", async ({ page }) => {
    await signIn(page, SUPER.email, SUPER.password);
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();

    // collapsed rail: the link keeps its name and tooltip
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    const help = page.getByRole("link", { name: "Help", exact: true });
    await expect(help).toHaveAttribute("title", "Help");
    await help.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { level: 1, name: "Super Admin manual" })).toBeVisible();
    await page.getByRole("button", { name: "Expand sidebar" }).click();

    // the manual: contents, search, back link
    await expect(page.getByRole("navigation", { name: "Contents" })).toBeVisible();
    await page.getByRole("searchbox", { name: "Search this manual" }).fill("late entry");
    await expect(page.getByRole("status").filter({ hasText: "sections match" })).toBeVisible();
    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
    await page.getByRole("link", { name: "← Back to dashboard" }).click();
    await expect(page).toHaveURL(/\/forecast$/);

    // phone: Help is in the drawer, which closes when it is chosen
    await page.setViewportSize({ width: 390, height: 800 });
    await page.getByRole("button", { name: "Open menu" }).click();
    const drawer = page.getByRole("dialog", { name: "Menu" });
    await drawer.getByRole("link", { name: "Help", exact: true }).click();
    await expect(drawer).toBeHidden();
    await expect(page.getByRole("heading", { level: 1, name: "Super Admin manual" })).toBeVisible();
    await expect(page.getByText("Contents", { exact: true }).first()).toBeVisible();   // folding contents list on narrow screens
  });
});
