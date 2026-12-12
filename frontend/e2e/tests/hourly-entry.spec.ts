import AxeBuilder from "@axe-core/playwright";
import { randomBytes } from "node:crypto";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { NEEDS_SUPER, SUPER, apiLogin, bearer, hasSuper, signIn, uniqueEmail } from "./helpers";

// Hourly entry (HE-1) in a real browser against a real API. The spec builds its own small network through the API: one Zone
// with two PBS, one Grid feeding both, three feeders assigned from YESTERDAY (Asia/Dhaka) and the standard operational schedule
// from the same day (the first schedule of a PBS without entries may start then). Every period of yesterday has ended, so the
// rows can be entered, and all are late: a reason is needed. Codes are unique per run; entries cannot be deleted, so the
// network stays; the accounts made here are deactivated afterwards.

const randomSecret = (): string => `E2e-${randomBytes(18).toString("base64url")}`;
const NEW_PASSWORD = randomSecret();
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];
const REASON = "meter readings arrived late from the substation";
const dhakaDay = (offsetDays: number): string =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Dhaka", year: "numeric", month: "2-digit", day: "2-digit" })
    .format(new Date(Date.now() + offsetDays * 86_400_000));
const YESTERDAY = dhakaDay(-1);

interface World {
  admin: Record<string, string>;
  zone: number; pa: { id: number; code: string }; pb: { id: number; code: string };
  feeders: { f1: string; f2: string; f3: string };
  operator: { id: number; email: string }; reb: { id: number; email: string };
}
let world: World | null = null;

async function post<T>(request: APIRequestContext, admin: Record<string, string>, path: string, data: unknown): Promise<T> {
  const res = await request.post(`/api/v1${path}`, { headers: admin, data });
  expect(res.status(), `${path}: ${await res.text()}`).toBeLessThan(300);
  return (await res.json()) as T;
}

async function account(request: APIRequestContext, admin: Record<string, string>, role: string, pbsId?: number): Promise<{ id: number; email: string }> {
  const email = uniqueEmail(`e2e-entry-${role.toLowerCase()}`);
  const body = await post<{ id: number; temporary_password: string }>(request, admin, "/users", {
    email, full_name: `E2E entry ${role}`, role, ...(pbsId !== undefined ? { pbs_id: pbsId } : {}),
  });
  const token = await apiLogin(request, email, body.temporary_password);
  const changed = await request.post("/api/v1/auth/change-password", {
    headers: bearer(token), data: { current_password: body.temporary_password, new_password: NEW_PASSWORD },
  });
  expect(changed.status(), await changed.text()).toBeLessThan(300);
  return { id: body.id, email };
}

async function entriesOf(request: APIRequestContext, admin: Record<string, string>, pbsId: number) {
  const res = await request.get(`/api/v1/entries?pbs_id=${pbsId}&date_from=${YESTERDAY}&date_to=${YESTERDAY}&limit=200`, { headers: admin });
  expect(res.status()).toBe(200);
  return ((await res.json()) as { items: { feeder_id: number; status: string; demand_mw: string | null; is_late: boolean; submitted_by: number | null }[] }).items;
}

/** Signs in and waits for the signed-in shell, so the next navigation does not cut the sign-in short. */
async function signedIn(page: Page, email: string, password: string): Promise<void> {
  await signIn(page, email, password);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

const cell = (page: Page, label: string) => page.getByLabel(new RegExp(`^${label}`));

async function typeRow(page: Page, feeder: string, hour: string, v: [string, string, string, string]) {
  await cell(page, `${feeder}, ${hour}, Received from grid`).fill(v[0]);
  await cell(page, `${feeder}, ${hour}, Local generation`).fill(v[1]);
  await cell(page, `${feeder}, ${hour}, Load shed`).fill(v[2]);
  await cell(page, `${feeder}, ${hour}, Loss`).fill(v[3]);
}

test.describe.serial("Hourly entry", () => {
  test.skip(!hasSuper, NEEDS_SUPER);

  test.beforeAll(async ({ request }) => {
    const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
    const sfx = `${Date.now().toString(36)}${randomBytes(2).toString("hex")}`.toUpperCase();
    const zone = await post<{ id: number }>(request, admin, "/zones", { code: `EZ${sfx}`, name: `E2E zone ${sfx}` });
    const pa = await post<{ id: number; code: string }>(request, admin, "/pbs", { zone_id: zone.id, code: `EA${sfx}`, name: `E2E PBS A ${sfx}` });
    const pb = await post<{ id: number; code: string }>(request, admin, "/pbs", { zone_id: zone.id, code: `EB${sfx}`, name: `E2E PBS B ${sfx}` });
    const grid = await post<{ id: number }>(request, admin, "/grids", { code: `EG${sfx}`, name: `E2E grid ${sfx}` });
    const feeders = { f1: `F1${sfx}`, f2: `F2${sfx}`, f3: `F3${sfx}` };
    const ids: Record<string, number> = {};
    for (const [key, code] of Object.entries(feeders)) ids[key] = (await post<{ id: number }>(request, admin, "/feeders", { grid_id: grid.id, code, name: code })).id;
    for (const [key, pbs] of [["f1", pa.id], ["f2", pa.id], ["f3", pb.id]] as const) {
      await post(request, admin, "/network-assignments", { feeder_id: ids[key], pbs_id: pbs, effective_from: YESTERDAY });
    }
    const schedules = (await (await request.get("/api/v1/operational-schedules?limit=200", { headers: admin })).json()) as {
      items: { schedule_key: string; versions: { id: number; version_no: number; period_minutes: number; day_start_minute: number }[] }[];
    };
    const standard = schedules.items.find((s) => s.schedule_key === "STANDARD-60-BEGINNING")?.versions.find((v) => v.version_no === 1);
    expect(standard, "the seeded STANDARD-60-BEGINNING v1 schedule").toBeDefined();
    for (const pbs of [pa.id, pb.id]) {
      await post(request, admin, "/pbs-operational-assignments", { pbs_id: pbs, schedule_version_id: standard?.id, effective_from: YESTERDAY });
    }
    world = {
      admin, zone: zone.id, pa, pb, feeders,
      operator: await account(request, admin, "PBS_OPERATOR", pa.id),
      reb: await account(request, admin, "REB_OPERATOR"),
    };
  });

  test.afterAll(async ({ request }) => {
    if (!world) return;
    for (const u of [world.operator, world.reb]) await request.patch(`/api/v1/users/${u.id}`, { headers: world.admin, data: { is_active: false } });
  });

  test("a PBS operator enters every measure of a row at once, gives the late reason, saves and submits", async ({ page, request }) => {
    const w = world as World;
    await signedIn(page, w.operator.email, NEW_PASSWORD);
    await page.goto(`/entries/enter?date=${YESTERDAY}&from=10`);
    await expect(page.getByRole("heading", { level: 1, name: "Hourly entry" })).toBeVisible();
    await expect(page.getByLabel("Zone (required)")).toHaveCount(0);                         // a PBS user never picks a Zone
    await expect(page.getByLabel("PBS (from your account)")).toHaveValue(new RegExp(w.pa.code));
    await expect(cell(page, `${w.feeders.f2}, 10:00, Received from grid`)).toBeVisible(); // the only Grid is chosen
    await expect(page.getByLabel(new RegExp(`^${w.feeders.f3}`))).toHaveCount(0);          // PB's feeder is not this PBS's

    await typeRow(page, w.feeders.f1, "10:00", ["120", "80", "10", "5"]);
    await expect(page.getByLabel(`${w.feeders.f1}, 10:00, demand`)).toHaveText("215.000");
    const save = page.getByRole("button", { name: "Save drafts (1)" });
    await expect(save).toBeDisabled();                                                     // late: a reason first
    await page.getByLabel("Reason for late entry").fill(REASON);
    await save.click();
    await expect(page.getByText("1 created, 0 updated, 0 unchanged, 0 rejected.")).toBeVisible();

    const saved = (await entriesOf(request, w.admin, w.pa.id))[0];
    expect(saved).toMatchObject({ status: "DRAFT", demand_mw: "215.000", is_late: true });   // the server derived the demand

    await page.getByRole("button", { name: "Submit drafts in view (1)" }).click();
    await expect(page.getByText(/1 submitted for approval/)).toBeVisible();
    expect((await entriesOf(request, w.admin, w.pa.id))[0]?.status).toBe("SUBMITTED");
    await expect(cell(page, `${w.feeders.f1}, 10:00, Received from grid`)).toHaveAttribute("readonly", "");
  });

  test("a REB operator chooses the Zone, opens one collapsed PBS and enters and submits for it", async ({ page, request }) => {
    const w = world as World;
    await signedIn(page, w.reb.email, NEW_PASSWORD);
    await page.goto(`/entries/enter?date=${YESTERDAY}&from=10`);
    const zone = page.getByLabel("Zone (required)");
    await expect(zone).toBeEnabled();
    await zone.selectOption(String(w.zone));
    const pa = page.getByRole("button", { name: new RegExp(w.pa.code) });
    const pb = page.getByRole("button", { name: new RegExp(w.pb.code) });
    await expect(pa).toHaveAttribute("aria-expanded", "false");                            // several PBS: collapsed
    await expect(pb).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator(`#entry-pbs-${w.pa.id}`).getByText("1 submitted")).toBeVisible();

    await pb.click();
    await page.locator(`#entry-pbs-${w.pb.id}`).getByRole("button", { name: /E2E grid/ }).click();
    await typeRow(page, w.feeders.f3, "10:00", ["40", "0", "2.5", "0.5"]);
    await expect(page.getByLabel(`${w.feeders.f3}, 10:00, demand`)).toHaveText("43.000");
    await page.getByLabel("Reason for late entry").fill(REASON);
    await page.getByRole("button", { name: "Save drafts (1)" }).click();
    await expect(page.getByText("1 created, 0 updated, 0 unchanged, 0 rejected.")).toBeVisible();

    await page.locator(`#entry-pbs-${w.pb.id}`).getByRole("button", { name: "Submit drafts (1)" }).click();
    await expect(page.getByText(/1 submitted for approval/)).toBeVisible();
    const pbEntry = (await entriesOf(request, w.admin, w.pb.id))[0];
    expect(pbEntry).toMatchObject({ status: "SUBMITTED", submitted_by: w.reb.id, demand_mw: "43.000" });
  });

  test("Missing data's Enter link opens the feeder's missing hours with Needs entry", async ({ page }) => {
    const w = world as World;
    await signedIn(page, w.operator.email, NEW_PASSWORD);
    await page.goto("/reports");
    await page.getByRole("tab", { name: "Missing data" }).click();
    await page.getByLabel("From", { exact: true }).fill(YESTERDAY);
    await page.getByLabel("To", { exact: true }).fill(YESTERDAY);
    const enter = page.getByRole("link", { name: new RegExp(`Enter missing values for ${w.pa.code} ${w.feeders.f2} on ${YESTERDAY}`) });
    await enter.click();
    await expect(page).toHaveURL(/\/entries\/enter\?.*status=NEEDS/);
    await expect(page.getByLabel("Status")).toHaveValue("NEEDS");
    await expect(cell(page, `${w.feeders.f2}, 00:00, Received from grid`)).toBeVisible();   // every hour of F2 is missing
    await expect(cell(page, `${w.feeders.f2}, 23:00, Received from grid`)).toBeVisible();
    await expect(page.getByLabel(new RegExp(`^${w.feeders.f1}, 10:00`))).toHaveCount(0);   // feeder filter from the link
  });

  test("the entry page passes axe, colour contrast included", async ({ page }) => {
    const w = world as World;
    await signedIn(page, w.operator.email, NEW_PASSWORD);
    await page.goto(`/entries/enter?date=${YESTERDAY}&from=10`);
    await expect(cell(page, `${w.feeders.f2}, 10:00, Received from grid`)).toBeVisible();
    const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });
});
