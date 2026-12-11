import AxeBuilder from "@axe-core/playwright";
import { randomBytes } from "node:crypto";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { NEEDS_SUPER, SUPER, apiLogin, bearer, hasSuper, signIn, uniqueEmail } from "./helpers";

// Zone forecast (C6-R, ZF-1..ZF-4) in a real browser. Forecast rows are written only by the forecasting worker, so this spec never
// creates any: it reads whatever the stack holds and checks that the screen shows exactly what the server computed, with the
// rules visible (a PARTIAL value is never called a Zone total, a MISSING hour has no number). The sums themselves are proved
// against seeded forecasts in backend/tests/integration/test_zone_forecast_api.py. Accounts made here are deactivated afterwards.

/** Random per run, so no credential is ever written in the repository. */
const randomSecret = (): string => `E2e-${randomBytes(18).toString("base64url")}`;
const NEW_PASSWORD = randomSecret();
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

// GF revision 2: a Zone hour is the sum of FEEDER forecasts (each feeder under the PBS it was assigned to in that hour)
interface Hour { local_hour: number; status: string; forecast_mw: string | null; available_feeder_count: number; total_feeder_count: number;
  missing_feeders: { code: string }[]; sources: { predicted_mw: string }[]; breakdown: { code: string; forecast_mw: string | null }[] }
interface ZoneForecast { zone_code: string; hours: Hour[]; daily: { available: boolean; reason: string } }

async function account(request: APIRequestContext, admin: Record<string, string>, role: string): Promise<{ id: number; email: string } | null> {
  const pbs = (await (await request.get("/api/v1/pbs?limit=1", { headers: admin })).json()) as { items: { id: number }[] };
  const pbsId = pbs.items[0]?.id;
  if (role.startsWith("PBS_") && pbsId === undefined) return null;
  const email = uniqueEmail(`e2e-zone-${role.toLowerCase()}`);
  const created = await request.post("/api/v1/users", {
    headers: admin, data: { email, full_name: `E2E zone ${role}`, role, ...(role.startsWith("PBS_") ? { pbs_id: pbsId } : {}) },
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

test.describe("Zone forecast", () => {
  test.skip(!hasSuper, NEEDS_SUPER);

  test("a super administrator reads the hourly Zone forecast exactly as the server computed it", async ({ page, request }) => {
    const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
    const zones = (await (await request.get("/api/v1/forecasting/zones?limit=200", { headers: admin })).json()) as { items: { id: number; code: string }[] };
    const targets = (await (await request.get("/api/v1/forecasting/target-definitions?limit=200", { headers: admin })).json()) as { items: { id: number; status: string }[] };

    await signIn(page, SUPER.email, SUPER.password);
    await page.getByRole("link", { name: "Zone forecast", exact: true }).click();
    await expect(page).toHaveURL(/\/forecasting\/zones/);
    await expect(page.getByRole("heading", { level: 1, name: "Zone forecast" })).toBeVisible();

    const zone = zones.items[0];
    const target = targets.items.find((t) => t.status === "APPROVED") ?? targets.items[0];
    if (zone === undefined || target === undefined) {
      await expect(page.getByText(zone === undefined ? /No Zone is available to you/ : /No forecasting target definition exists yet/)).toBeVisible();
      test.info().annotations.push({ type: "data", description: "no Zone or no target definition on this stack: empty state checked only" });
      return;
    }
    await page.getByLabel("Forecast date").fill("2026-01-10");
    await page.getByLabel("Lead time").selectOption("1");
    const res = await request.get(`/api/v1/forecasting/zones/${zone.id}?forecast_date=2026-01-10&target_definition_id=${target.id}&horizon=1`, { headers: admin });
    expect(res.status(), await res.text()).toBe(200);
    const fc = (await res.json()) as ZoneForecast;
    expect(fc.hours).toHaveLength(24);

    const table = page.getByRole("table");
    await expect(table.getByRole("row")).toHaveCount(25); // header + 24 hours
    for (const h of fc.hours) {
      // the server's own rules hold for whatever data exists
      if (h.status === "MISSING") expect(h.forecast_mw).toBeNull();
      else expect(thousandths(h.forecast_mw!)).toBe(h.sources.reduce((s, x) => s + thousandths(x.predicted_mw), 0));
      expect(h.status === "COMPLETE").toBe(h.missing_feeders.length === 0 && h.available_feeder_count > 0);
      expect(h.breakdown.reduce((s, b) => s + (b.forecast_mw === null ? 0 : thousandths(b.forecast_mw)), 0))
        .toBe(h.forecast_mw === null ? 0 : thousandths(h.forecast_mw)); // the PBS values add up to the Zone value
      // and the screen shows exactly that
      const row = table.getByRole("row").filter({ hasText: hourText(h.local_hour) });
      await expect(row).toContainText(LABEL[h.status]!);
      await expect(row).toContainText(`${h.available_feeder_count} of ${h.total_feeder_count}`);
      if (h.status === "PARTIAL") await expect(row).toContainText("not a Zone total");
      if (h.status === "MISSING") await expect(row).toContainText("No forecast");
    }

    await page.getByRole("tab", { name: "Daily" }).click();
    await expect(page.getByText("Daily Zone forecast is not available")).toBeVisible();
    expect(fc.daily.available).toBe(false);

    const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([]);
  });

  test("without forecast:zone_read there is no menu item, no page and no API; a viewer sees only fully granted Zones", async ({ page, request }) => {
    const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
    const zones = (await (await request.get("/api/v1/forecasting/zones?limit=1", { headers: admin })).json()) as { items: { id: number }[] };
    const anyZone = zones.items[0]?.id ?? 1;
    const made: number[] = [];
    try {
      const operator = await account(request, admin, "PBS_OPERATOR");
      if (operator === null) test.info().annotations.push({ type: "skipped-role", description: "PBS_OPERATOR: needs a PBS" });
      else {
        made.push(operator.id);
        const token = bearer(await apiLogin(request, operator.email, NEW_PASSWORD));
        expect((await request.get("/api/v1/forecasting/zones", { headers: token })).status()).toBe(403);
        expect((await request.get(`/api/v1/forecasting/zones/${anyZone}?forecast_date=2026-01-10&target_definition_id=1`, { headers: token })).status()).toBe(403);
        await signIn(page, operator.email, NEW_PASSWORD);
        await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
        await expect(page.getByRole("link", { name: "Zone forecast", exact: true })).toHaveCount(0);
        await page.goto("/forecasting/zones");
        await expect(page.getByText("You do not have access to this page")).toBeVisible();
        await page.getByRole("button", { name: "Sign out" }).click();
        await expect(page).toHaveURL(/\/login/);
      }

      const viewer = await account(request, admin, "REB_REPORT_VIEWER"); // no grants: no Zone is fully readable
      made.push(viewer!.id);
      const vt = bearer(await apiLogin(request, viewer!.email, NEW_PASSWORD));
      const listed = (await (await request.get("/api/v1/forecasting/zones", { headers: vt })).json()) as { items: unknown[] };
      expect(listed.items).toEqual([]);
      if (zones.items[0] !== undefined) {
        expect((await request.get(`/api/v1/forecasting/zones/${anyZone}?forecast_date=2026-01-10&target_definition_id=1`, { headers: vt })).status()).toBe(404);
      }
      await signIn(page, viewer!.email, NEW_PASSWORD);
      await page.getByRole("link", { name: "Zone forecast", exact: true }).click();
      await expect(page.getByText(/No Zone is available to you/)).toBeVisible();
    } finally {
      for (const id of made) await request.patch(`/api/v1/users/${id}`, { headers: admin, data: { is_active: false } });
    }
  });
});
