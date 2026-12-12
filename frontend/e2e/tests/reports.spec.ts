import AxeBuilder from "@axe-core/playwright";
import { randomBytes } from "node:crypto";
import { readFile } from "node:fs/promises";
import { expect, test, type APIRequestContext, type Download, type Page } from "@playwright/test";
import { NEEDS_SUPER, SUPER, apiLogin, bearer, hasSuper, signIn, uniqueEmail } from "./helpers";

// Reports (REP-2) in a real browser against a real API. The spec builds its own network through the API (one Zone, two PBS, one
// Grid, three feeders, the standard schedule from FOUR DAYS AGO, Asia/Dhaka), a REB operator enters and submits that day's values and
// the super administrator approves them (the approver is never the submitter, D-03), so the reports' default statuses count them.
// Every query is narrowed to this run's Zone, so other data in the database never changes the expected figures:
//   PA: F1 08:00 = 120 + 80 + 10 + 5 = 215, F1 09:00 = 100 + 50 + 0 + 0 = 150 (F2 has no values);  PB: F3 08:00 = 10 + 10 = 20.
// Entries cannot be deleted, so the network stays; the accounts made here are deactivated afterwards.

const randomSecret = (): string => `E2e-${randomBytes(18).toString("base64url")}`;
const NEW_PASSWORD = randomSecret();
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];
const REASON = "meter readings arrived late from the substation";
const dhakaDay = (offsetDays: number): string =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Dhaka", year: "numeric", month: "2-digit", day: "2-digit" })
    .format(new Date(Date.now() + offsetDays * 86_400_000));
// Four days back, not yesterday: every period of the day has ended even if the test machine's clock and the server's disagree by
// a day or more (seen on WSL2, whose clock can jump by about 36 hours).
const DAY = dhakaDay(-4);

type Admin = Record<string, string>;
interface Account { id: number; email: string }
interface World {
  admin: Admin; zone: { id: number; code: string };
  pa: { id: number; code: string }; pb: { id: number; code: string };
  f: { f1: string; f2: string; f3: string }; feederIds: Record<string, number>;
  reb: Account; viewer: Account; rebViewer: Account;
}
let world: World | null = null;

async function post<T>(request: APIRequestContext, headers: Admin, path: string, data: unknown): Promise<T> {
  const res = await request.post(`/api/v1${path}`, { headers, data });
  expect(res.status(), `${path}: ${await res.text()}`).toBeLessThan(300);
  return (await res.json()) as T;
}

async function account(request: APIRequestContext, admin: Admin, role: string, pbsId?: number): Promise<Account> {
  const email = uniqueEmail(`e2e-reports-${role.toLowerCase()}`);
  const body = await post<{ id: number; temporary_password: string }>(request, admin, "/users", {
    email, full_name: `E2E reports ${role}`, role, ...(pbsId !== undefined ? { pbs_id: pbsId } : {}),
  });
  const token = await apiLogin(request, email, body.temporary_password);
  const changed = await request.post("/api/v1/auth/change-password", {
    headers: bearer(token), data: { current_password: body.temporary_password, new_password: NEW_PASSWORD },
  });
  expect(changed.status(), await changed.text()).toBeLessThan(300);
  return { id: body.id, email };
}

async function signedIn(page: Page, email: string, password: string): Promise<void> {
  await signIn(page, email, password);
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

/** The saved file of a download started by clicking `name`, as text (CSV) or bytes. */
async function download(page: Page, name: string): Promise<{ file: Download; body: Buffer }> {
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name }).click()]);
  const path = await file.path();
  return { file, body: await readFile(path) };
}

/** RFC 4180 records (quoted fields may hold commas, quotes and line breaks), after the UTF-8 BOM. */
function csvRecords(body: Buffer): string[][] {
  const text = body.toString("utf-8").replace(/^\uFEFF/, "");
  const rows: string[][] = [];
  let row: string[] = [], cell = "", quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') quoted = false; else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\r" && text[i + 1] === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; i++; }
    else cell += c;
  }
  if (cell !== "" || row.length > 0) { row.push(cell); rows.push(row); }
  return rows;
}
/** The caveat lines ('#' records, one field each) of a CSV download. */
const csvLines = (body: Buffer): string[] => csvRecords(body).filter((r) => r[0]?.startsWith("#")).map((r) => r[0] ?? "");
/** The first cell of every data row (after the header row). */
const firstCells = (body: Buffer): string[] => csvRecords(body).filter((r) => !r[0]?.startsWith("#")).slice(1).map((r) => r[0] ?? "");

/** The `reports.export` audit rows of one account. Matched by content, not by order: the list is newest first by timestamp, and
 *  a test machine whose clock jumps can put an older row first. */
async function exportAudits(request: APIRequestContext, admin: Admin, actor: number): Promise<Record<string, unknown>[]> {
  const res = await request.get(`/api/v1/audit-logs?action_prefix=reports.export&actor_user_id=${actor}&limit=200`, { headers: admin });
  expect(res.status()).toBe(200);
  return ((await res.json()) as { items: { new_values: Record<string, unknown> }[] }).items.map((i) => i.new_values);
}

test.describe.serial("Reports", () => {
  test.skip(!hasSuper, NEEDS_SUPER);

  test.beforeAll(async ({ request }) => {
    const admin = bearer(await apiLogin(request, SUPER.email, SUPER.password));
    const sfx = `${Date.now().toString(36)}${randomBytes(2).toString("hex")}`.toUpperCase();
    const zone = await post<{ id: number; code: string }>(request, admin, "/zones", { code: `RZ${sfx}`, name: `E2E report zone ${sfx}` });
    const pa = await post<{ id: number; code: string }>(request, admin, "/pbs", { zone_id: zone.id, code: `RA${sfx}`, name: `E2E report PBS A ${sfx}` });
    const pb = await post<{ id: number; code: string }>(request, admin, "/pbs", { zone_id: zone.id, code: `RB${sfx}`, name: `E2E report PBS B ${sfx}` });
    const grid = await post<{ id: number }>(request, admin, "/grids", { code: `RG${sfx}`, name: `E2E report grid ${sfx}` });
    const f = { f1: `R1${sfx}`, f2: `R2${sfx}`, f3: `R3${sfx}` };
    const feederIds: Record<string, number> = {};
    for (const [key, code] of Object.entries(f)) feederIds[key] = (await post<{ id: number }>(request, admin, "/feeders", { grid_id: grid.id, code, name: code })).id;
    for (const [key, pbs] of [["f1", pa.id], ["f2", pa.id], ["f3", pb.id]] as const) {
      await post(request, admin, "/network-assignments", { feeder_id: feederIds[key], pbs_id: pbs, effective_from: DAY });
    }
    const schedules = (await (await request.get("/api/v1/operational-schedules?limit=200", { headers: admin })).json()) as {
      items: { schedule_key: string; versions: { id: number; version_no: number }[] }[];
    };
    const standard = schedules.items.find((s) => s.schedule_key === "STANDARD-60-BEGINNING")?.versions.find((v) => v.version_no === 1);
    expect(standard, "the seeded STANDARD-60-BEGINNING v1 schedule").toBeDefined();
    for (const pbs of [pa.id, pb.id]) {
      await post(request, admin, "/pbs-operational-assignments", { pbs_id: pbs, schedule_version_id: standard?.id, effective_from: DAY });
    }
    const reb = await account(request, admin, "REB_OPERATOR");
    const viewer = await account(request, admin, "PBS_REPORT_VIEWER", pa.id);
    const rebViewer = await account(request, admin, "REB_REPORT_VIEWER");   // reports:read without entries:read
    const operator = bearer(await apiLogin(request, reb.email, NEW_PASSWORD));
    const values: [string, number, [number, number, number, number]][] = [
      ["f1", 8, [120, 80, 10, 5]], ["f1", 9, [100, 50, 0, 0]], ["f3", 8, [10, 10, 0, 0]],
    ];
    for (const [key, hour, [grid_mw, gen, shed, loss]] of values) {
      const e = await post<{ id: number; version: number }>(request, operator, "/entries", {
        feeder_id: feederIds[key], entry_date: DAY, entry_hour: hour, late_reason: REASON,
        received_from_grid_mw: grid_mw, local_generation_mw: gen, loadshed_mw: shed, loss_mw: loss,
      });
      const s = await post<{ version: number }>(request, operator, `/entries/${e.id}/transitions`, { action: "SUBMIT", version: e.version });
      const a = await post<{ status: string }>(request, admin, `/entries/${e.id}/transitions`, { action: "APPROVE", version: s.version });
      expect(a.status).toBe("APPROVED");
    }
    world = { admin, zone, pa, pb, f, feederIds, reb, viewer, rebViewer };
  });

  test.afterAll(async ({ request }) => {
    if (!world) return;
    for (const u of [world.reb, world.viewer, world.rebViewer]) await request.patch(`/api/v1/users/${u.id}`, { headers: world.admin, data: { is_active: false } });
  });

  test("filters narrow the report, live in the address, survive a reload, and the full CSV download carries them", async ({ page, request }) => {
    const w = world as World;
    const me = (await (await request.get("/api/v1/auth/me", { headers: w.admin })).json()) as { id: number };
    await signedIn(page, SUPER.email, SUPER.password);
    await page.goto(`/reports?from=${DAY}&to=${DAY}`);
    await expect(page.getByRole("heading", { level: 1, name: "Reports" })).toBeVisible();
    await page.getByLabel("Zone", { exact: true }).selectOption(String(w.zone.id));
    await expect(page).toHaveURL(new RegExp(`zone=${w.zone.id}`));

    const table = page.getByRole("table", { name: /Daily pbs report/ });
    await expect(table.getByRole("row", { name: new RegExp(w.pa.code) })).toContainText("215.000");   // PA's peak hour, 08:00
    await expect(table.getByRole("row", { name: new RegExp(w.pb.code) })).toContainText("20.000");
    await expect(table.getByRole("columnheader", { name: /Peak demand/ })).toBeVisible();

    await page.getByLabel("Hour", { exact: true }).selectOption("9");
    await page.getByLabel("Up to hour").selectOption("9");
    await expect(page).toHaveURL(/hour_from=9/);
    await expect(table.getByRole("columnheader", { name: /Highest in selected hours/ })).toBeVisible();   // REP-2-Q1
    await expect(table.getByRole("row", { name: new RegExp(w.pa.code) })).toContainText("150.000");
    await expect(table.getByRole("row", { name: new RegExp(w.pb.code) })).toHaveCount(0);             // PB has nothing at 09:00

    await page.reload();                                                                              // the address holds the state
    await expect(page.getByLabel("Zone", { exact: true })).toHaveValue(String(w.zone.id));
    await expect(page.getByLabel("Hour", { exact: true })).toHaveValue("9");
    await expect(page.getByRole("table", { name: /Daily pbs report/ }).getByRole("row", { name: new RegExp(w.pa.code) })).toContainText("150.000");

    const { file, body } = await download(page, "Download full report (CSV)");
    expect(file.suggestedFilename()).toBe(`bpms-pbs-daily-zone-${w.zone.code}-h9-9-${DAY}-${DAY}.csv`);
    const lines = csvLines(body);
    expect(lines).toContain(`# Filters: Zone ${w.zone.code}, 09:00 to 09:59`);
    expect(lines).toContain("# Data you may read: all PBS");
    expect(firstCells(body)).toEqual([w.pa.code]);
    expect(await exportAudits(request, w.admin, me.id)).toContainEqual(expect.objectContaining({
      kind: "entity", format: "csv", grain: "DAILY", rows: 1,
      filters: expect.objectContaining({ zone_id: w.zone.id, hour_from: 9, hour_to: 9 }),
    }));

    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(page).not.toHaveURL(/zone=|hour_from=/);
  });

  test("Feeder level with Whole period gives one row per feeder; Excel, Time of use and Missing data downloads follow the same filters", async ({ page, request }) => {
    const w = world as World;
    await signedIn(page, SUPER.email, SUPER.password);
    await page.goto(`/reports?from=${DAY}&to=${DAY}&entity=feeders&grain=PERIOD&zone=${w.zone.id}`);
    const table = page.getByRole("table", { name: new RegExp(`Whole-period feeders report, ${DAY} to ${DAY}`) });
    await expect(table.getByRole("row", { name: new RegExp(w.f.f1) })).toContainText("215.000");
    await expect(table.getByRole("row", { name: new RegExp(w.f.f3) })).toContainText("20.000");
    await expect(table.getByRole("row", { name: new RegExp(w.f.f2) })).toHaveCount(0);                // no values, no row
    await expect(page.getByLabel("Report on").first()).toHaveValue("feeders");
    await expect(page.getByLabel("Detail")).toHaveValue("PERIOD");

    const { file, body } = await download(page, "Download full report (Excel)");
    expect(file.suggestedFilename()).toBe(`bpms-feeder-period-zone-${w.zone.code}-${DAY}-${DAY}.xlsx`);
    expect(body.subarray(0, 2).toString()).toBe("PK");                                               // an xlsx is a zip

    await page.getByRole("tab", { name: "Time of use" }).click();
    await expect(page).toHaveURL(/tab=tou/);
    await expect(page.getByRole("table", { name: /Time-of-use/ }).or(page.getByText(/No entries with the selected statuses/))).toBeVisible();
    const tou = await download(page, "Download full report (CSV)");
    expect(tou.file.suggestedFilename()).toBe(`bpms-feeder-tou-summary-zone-${w.zone.code}-${DAY}-${DAY}.csv`);   // one "Report on" for both tabs
    expect(csvLines(tou.body).some((l) => l.startsWith("# Holiday calendar revision"))).toBe(true);

    await page.getByRole("tab", { name: "Missing data" }).click();
    const miss = await download(page, "Download full report (PDF)");
    expect(miss.body.subarray(0, 4).toString()).toBe("%PDF");
    const api = await request.get(`/api/v1/reports/missing-data?date_from=${DAY}&date_to=${DAY}&zone_id=${w.zone.id}`, { headers: w.admin });
    expect(((await api.json()) as { total: number }).total).toBeGreaterThanOrEqual(3);                // F1, F2, F3 each miss hours
  });

  test("a PBS report viewer sees only their own PBS, its feeders and downloads, and cannot reach the other PBS", async ({ page, request }) => {
    const w = world as World;
    await signedIn(page, w.viewer.email, NEW_PASSWORD);
    await page.goto(`/reports?from=${DAY}&to=${DAY}&entity=feeders&grain=PERIOD`);
    const table = page.getByRole("table", { name: /Whole-period feeders report/ });
    await expect(table.getByRole("row", { name: new RegExp(w.f.f1) })).toContainText("215.000");
    await expect(table.getByRole("row", { name: new RegExp(w.f.f3) })).toHaveCount(0);                // PB's feeder (REP-2-Q5)

    await page.getByRole("tab", { name: "Data quality" }).click();
    const { body } = await download(page, "Download full report (CSV)");
    const lines = csvLines(body);
    expect(lines.some((l) => l.startsWith(`# Data you may read: PBS ${w.pa.code} only`))).toBe(true);
    expect(firstCells(body)).toEqual([w.pa.code]);
    expect(await exportAudits(request, w.admin, w.viewer.id)).toContainEqual(expect.objectContaining({ kind: "quality", format: "csv", rows: 1 }));

    await page.goto(`/reports?from=${DAY}&to=${DAY}&pbs=${w.pb.id}`);                                 // a tampered address
    await expect(page.getByText(new RegExp(w.pb.code))).toHaveCount(0);
    const token = bearer(await apiLogin(request, w.viewer.email, NEW_PASSWORD));
    for (const url of [
      `/api/v1/reports/pbs?date_from=${DAY}&date_to=${DAY}&pbs_id=${w.pb.id}`,
      `/api/v1/reports/export?date_from=${DAY}&date_to=${DAY}&kind=missing&format=csv&feeder_id=${w.feederIds.f3}`,
      `/api/v1/reports/export?date_from=${DAY}&date_to=${DAY}&kind=entity&entity=feeder&format=xlsx&pbs_id=${w.pb.id}`,
    ]) {
      expect((await request.get(url, { headers: token })).status(), url).toBe(404);
    }
  });

  test("Late entries shows each PBS's late writes and reasons to accounts that read entries, never to a REB report viewer", async ({ page, request }) => {
    const w = world as World;
    // The values were entered four days after their day had ended, so the server recorded every one of them as late.
    await signedIn(page, SUPER.email, SUPER.password);
    await page.goto(`/reports?from=${DAY}&to=${DAY}&zone=${w.zone.id}`);
    await page.getByRole("tab", { name: "Late entries" }).click();
    await expect(page).toHaveURL(/tab=late/);
    await expect(page.getByText(/None ticked: Late entries counts every status/)).toBeVisible();
    const table = page.getByRole("table", { name: "Late entries by PBS and day" });
    const pa = table.getByRole("row", { name: new RegExp(w.pa.code) });
    await expect(pa).toContainText("100.00");                                                        // 2 of 2 judged entries late
    await expect(pa).toContainText(REASON);
    await expect(table.getByRole("row", { name: new RegExp(w.pb.code) })).toContainText("100.00");
    const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);

    const { file, body } = await download(page, "Download full report (CSV)");
    expect(file.suggestedFilename()).toBe(`bpms-late-entries-zone-${w.zone.code}-${DAY}-${DAY}.csv`);
    const records = csvRecords(body).filter((r) => !r[0]?.startsWith("#"));
    expect(records[0]?.slice(0, 3)).toEqual(["Date", "PBS", "PBS name"]);
    expect(records.slice(1).map((r) => r[1])).toEqual([w.pa.code, w.pb.code]);
    expect(records[1]?.at(-1)).toBe(REASON);
    const me = (await (await request.get("/api/v1/auth/me", { headers: w.admin })).json()) as { id: number };
    const audits = await exportAudits(request, w.admin, me.id);
    expect(audits).toContainEqual(expect.objectContaining({ kind: "late", format: "csv", rows: 2, filters: expect.objectContaining({ zone_id: w.zone.id }) }));
    expect(JSON.stringify(audits)).not.toContain(REASON);                                              // reasons never reach the audit

    // A PBS report viewer reads entries of their own PBS: the tab is there, with their PBS only.
    await page.context().clearCookies();
    await signedIn(page, w.viewer.email, NEW_PASSWORD);
    await page.goto(`/reports?from=${DAY}&to=${DAY}&tab=late`);
    const mine = page.getByRole("table", { name: "Late entries by PBS and day" });
    await expect(mine.getByRole("row", { name: new RegExp(w.pa.code) })).toContainText(REASON);
    await expect(mine.getByRole("row", { name: new RegExp(w.pb.code) })).toHaveCount(0);

    // A REB report viewer has reports:read but not entries:read (REP-2-Q2): no tab, even from the address, and 403 from the API.
    await page.context().clearCookies();
    await signedIn(page, w.rebViewer.email, NEW_PASSWORD);
    await page.goto(`/reports?from=${DAY}&to=${DAY}&tab=late`);
    await expect(page.getByRole("tab", { name: "PBS / Grid / Zone", selected: true })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Late entries" })).toHaveCount(0);
    await expect(page.getByText(REASON)).toHaveCount(0);
    const token = bearer(await apiLogin(request, w.rebViewer.email, NEW_PASSWORD));
    for (const url of [
      `/api/v1/reports/late-entries?date_from=${DAY}&date_to=${DAY}`,
      `/api/v1/reports/export?date_from=${DAY}&date_to=${DAY}&kind=late&format=csv`,
    ]) {
      expect((await request.get(url, { headers: token })).status(), url).toBe(403);
    }
  });

  test("the filtered Reports page passes axe, colour contrast included", async ({ page }) => {
    const w = world as World;
    await signedIn(page, SUPER.email, SUPER.password);
    await page.goto(`/reports?from=${DAY}&to=${DAY}&zone=${w.zone.id}&hour_from=8&hour_to=9`);
    await expect(page.getByRole("table", { name: /Daily pbs report/ })).toBeVisible();
    const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });
});
