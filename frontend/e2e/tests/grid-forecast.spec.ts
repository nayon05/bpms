import AxeBuilder from "@axe-core/playwright";
import { randomBytes } from "node:crypto";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { NEEDS_SUPER, SUPER, apiLogin, bearer, hasSuper, signIn, uniqueEmail } from "./helpers";

// Grid and BREB forecasts (GF-1..GF-15) in a real browser. Feeder forecast rows are written only by the forecasting worker, so this spec
// never creates any: it reads whatever the stack holds and checks that the screen shows exactly what the server computed, with
// the rules visible (a PARTIAL value is never called a Grid total, a MISSING hour has no number, no daily view). The sums
// themselves are proved against seeded feeder forecasts in backend/tests/integration/test_grid_forecast_api.py. Accounts made
// here are deactivated afterwards.

/** Random per run, so no credential is ever written in the repository. */
const randomSecret = (): string => `E2e-${randomBytes(18).toString("base64url")}`;
const NEW_PASSWORD = randomSecret();
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

interface Hour { local_hour: number; status: string; forecast_mw: string | null; available_feeder_count: number; total_feeder_count: number;
  missing_feeders: { code: string }[]; sources: { predicted_mw: string }[] }
interface GridForecast { grid_code: string; hours: Hour[] }

async function account(request: APIRequestContext, admin: Record<string, string>, role: string): Promise<{ id: number; email: string } | null> {
  const pbs = (await (await request.get("/api/v1/pbs?limit=1", { headers: admin })).json()) as { items: { id: number }[] };
  const pbsId = pbs.items[0]?.id;
  if (role.startsWith("PBS_") && pbsId === undefined) return null;
  const email = uniqueEmail(`e2e-grid-${role.toLowerCase()}`);
  const created = await request.post("/api/v1/users", {
    headers: admin, data: { email, full_name: `E2E grid ${role}`, role, ...(role.startsWith("PBS_") ? { pbs_id: pbsId } : {}) },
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

const LABEL: Record<string, string> = { COMPLETE: "Complete", PARTIAL: "Partial", MISSING: "Missing" };
const hourText = (h: number) => `${String(h).padStart(2, "0")}:00–${String((h + 1) % 24).padStart(2, "0")}:00`;
const thousandths = (v: string) => Math.round(Number(v) * 1000);

test.describe("Grid forecast", () => {
  test.skip(!hasSuper, NEEDS_SUPER);

  test("a super administrator reads the hourly Grid forecast exactly as the server computed it", async ({ page, request }) => {
    const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
    const grids = (await (await request.get("/api/v1/forecasting/grids?limit=200", { headers: admin })).json()) as { items: { id: number; code: string }[] };
    const targets = (await (await request.get("/api/v1/forecasting/target-definitions?limit=200", { headers: admin })).json()) as { items: { id: number; status: string }[] };

    await signIn(page, SUPER.email, SUPER.password);
    await page.getByRole("link", { name: "Grid forecast", exact: true }).click();
    await expect(page).toHaveURL(/\/forecasting\/grids/);
    await expect(page.getByRole("heading", { level: 1, name: "Grid forecast" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Daily" })).toHaveCount(0); // GF-4: hourly only

    const grid = grids.items[0];
    const target = targets.items.find((t) => t.status === "APPROVED") ?? targets.items[0];
    if (grid === undefined || target === undefined) {
      await expect(page.getByText(grid === undefined ? /No Grid exists yet/ : /No forecasting target definition exists yet/)).toBeVisible();
      test.info().annotations.push({ type: "data", description: "no Grid or no target definition on this stack: empty state checked only" });
      return;
    }
    await page.getByLabel("Forecast date").fill("2026-01-10");
    await page.getByLabel("Lead time").selectOption("1");
    const res = await request.get(`/api/v1/forecasting/grids/${grid.id}?forecast_date=2026-01-10&target_definition_id=${target.id}&horizon=1`, { headers: admin });
    expect(res.status(), await res.text()).toBe(200);
    const fc = (await res.json()) as GridForecast;
    expect(fc.hours).toHaveLength(24);
    expect("daily" in fc).toBe(false);

    const table = page.getByRole("table");
    await expect(table.getByRole("row")).toHaveCount(25); // header + 24 hours
    for (const h of fc.hours) {
      if (h.status === "MISSING") expect(h.forecast_mw).toBeNull();
      else expect(thousandths(h.forecast_mw!)).toBe(h.sources.reduce((s, x) => s + thousandths(x.predicted_mw), 0));
      expect(h.status === "COMPLETE").toBe(h.missing_feeders.length === 0 && h.available_feeder_count > 0);
      const row = table.getByRole("row").filter({ hasText: hourText(h.local_hour) });
      await expect(row).toContainText(LABEL[h.status]!);
      await expect(row).toContainText(`${h.available_feeder_count} of ${h.total_feeder_count}`);
      if (h.status === "PARTIAL") await expect(row).toContainText("not a Grid total");
      if (h.status === "MISSING") await expect(row).toContainText("No forecast");
    }

    const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([]);
  });

  test("without forecast:grid_read there is no menu item, no page and no API; a REB report viewer gets no Grid", async ({ page, request }) => {
    const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
    const grids = (await (await request.get("/api/v1/forecasting/grids?limit=1", { headers: admin })).json()) as { items: { id: number }[] };
    const anyGrid = grids.items[0]?.id ?? 1;
    const made: number[] = [];
    try {
      const operator = await account(request, admin, "PBS_OPERATOR");
      if (operator === null) test.info().annotations.push({ type: "skipped-role", description: "PBS_OPERATOR: needs a PBS" });
      else {
        made.push(operator.id);
        const token = bearer(await apiLogin(request, operator.email, NEW_PASSWORD));
        expect((await request.get("/api/v1/forecasting/grids", { headers: token })).status()).toBe(403);
        expect((await request.get(`/api/v1/forecasting/grids/${anyGrid}?forecast_date=2026-01-10&target_definition_id=1`, { headers: token })).status()).toBe(403);
        await signIn(page, operator.email, NEW_PASSWORD);
        await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
        await expect(page.getByRole("link", { name: "Grid forecast", exact: true })).toHaveCount(0);
        await page.goto("/forecasting/grids");
        await expect(page.getByText("You do not have access to this page")).toBeVisible();
        await page.getByRole("button", { name: "Sign out" }).click();
        await expect(page).toHaveURL(/\/login/);
      }

      const viewer = await account(request, admin, "REB_REPORT_VIEWER"); // GF-8: not an all-PBS scope
      made.push(viewer!.id);
      const vt = bearer(await apiLogin(request, viewer!.email, NEW_PASSWORD));
      const listed = (await (await request.get("/api/v1/forecasting/grids", { headers: vt })).json()) as { items: unknown[] };
      expect(listed.items).toEqual([]);
      expect((await request.get(`/api/v1/forecasting/grids/${anyGrid}?forecast_date=2026-01-10&target_definition_id=1`, { headers: vt })).status()).toBe(404);
      await signIn(page, viewer!.email, NEW_PASSWORD);
      await page.getByRole("link", { name: "Grid forecast", exact: true }).click();
      await expect(page.getByText(/available only to accounts that can see every PBS/)).toBeVisible();
    } finally {
      for (const id of made) await request.patch(`/api/v1/users/${id}`, { headers: admin, data: { is_active: false } });
    }
  });
});

interface AggHour { local_hour: number; status: string; forecast_mw: string | null; available_feeder_count: number; total_feeder_count: number;
  sources: { predicted_mw: string }[]; breakdown: { code: string; forecast_mw: string | null }[] }

test.describe("BREB forecast", () => {
  test.skip(!hasSuper, NEEDS_SUPER);

  test("an all-PBS account reads BREB exactly as the server computed it; Zones add up to it; others get nothing", async ({ page, request }) => {
    const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
    const targets = (await (await request.get("/api/v1/forecasting/target-definitions?limit=200", { headers: admin })).json()) as { items: { id: number; status: string }[] };
    await signIn(page, SUPER.email, SUPER.password);
    await page.getByRole("link", { name: "BREB forecast", exact: true }).click();
    await expect(page).toHaveURL(/\/forecasting\/breb/);
    await expect(page.getByRole("heading", { level: 1, name: "BREB forecast" })).toBeVisible();
    const target = targets.items.find((t) => t.status === "APPROVED") ?? targets.items[0];
    if (target === undefined) {
      await expect(page.getByText(/No forecasting target definition exists yet/)).toBeVisible();
      test.info().annotations.push({ type: "data", description: "no target definition on this stack: empty state checked only" });
    } else {
      await page.getByLabel("Forecast date").fill("2026-01-10");
      const res = await request.get(`/api/v1/forecasting/breb?forecast_date=2026-01-10&target_definition_id=${target.id}&horizon=1`, { headers: admin });
      if (res.status() === 409) {
        test.info().annotations.push({ type: "data", description: "target does not sum feeders: refusal checked only" });
      } else {
        expect(res.status(), await res.text()).toBe(200);
        const fc = (await res.json()) as { hours: AggHour[] };
        expect(fc.hours).toHaveLength(24);
        const table = page.getByRole("table");
        await expect(table.getByRole("row")).toHaveCount(25);
        for (const h of fc.hours) {
          if (h.status === "MISSING") expect(h.forecast_mw).toBeNull();
          else expect(thousandths(h.forecast_mw!)).toBe(h.sources.reduce((s, x) => s + thousandths(x.predicted_mw), 0));
          // the Zones' own values add up to the BREB value (each feeder-hour once)
          expect(h.breakdown.reduce((s, z) => s + (z.forecast_mw === null ? 0 : thousandths(z.forecast_mw)), 0))
            .toBe(h.forecast_mw === null ? 0 : thousandths(h.forecast_mw));
          const row = table.getByRole("row").filter({ hasText: hourText(h.local_hour) });
          await expect(row).toContainText(LABEL[h.status]!);
          if (h.status === "PARTIAL") await expect(row).toContainText("not a BREB total");
          if (h.status === "MISSING") await expect(row).toContainText("No forecast");
        }
        const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
        expect(results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([]);
      }
    }
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);

    const made: number[] = [];
    try {
      const viewer = await account(request, admin, "REB_REPORT_VIEWER"); // GF-12: GRANTED scope never reads BREB
      made.push(viewer!.id);
      const vt = bearer(await apiLogin(request, viewer!.email, NEW_PASSWORD));
      expect((await request.get(`/api/v1/forecasting/breb?forecast_date=2026-01-10&target_definition_id=${target?.id ?? 1}`, { headers: vt })).status()).toBe(404);
      const operator = await account(request, admin, "PBS_OPERATOR");
      if (operator !== null) {
        made.push(operator.id);
        const ot = bearer(await apiLogin(request, operator.email, NEW_PASSWORD));
        expect((await request.get(`/api/v1/forecasting/breb?forecast_date=2026-01-10&target_definition_id=${target?.id ?? 1}`, { headers: ot })).status()).toBe(403);
      }
      await signIn(page, viewer!.email, NEW_PASSWORD);
      await page.getByRole("link", { name: "BREB forecast", exact: true }).click();
      await expect(page.getByText(/available only to accounts that can see every PBS/)).toBeVisible();
    } finally {
      for (const id of made) await request.patch(`/api/v1/users/${id}`, { headers: admin, data: { is_active: false } });
    }
  });
});
