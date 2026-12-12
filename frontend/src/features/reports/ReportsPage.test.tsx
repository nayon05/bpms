import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CompletenessRow, DailyRow, Feeder, Grid, LateRow, MissingRow, Pbs, PeriodRow, ReportMeta, ReportPage, TouReportPage, Zone } from "../../api/types";
import type { CurrentUser } from "../../lib/permissions";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ReportsPage } from "./ReportsPage";

const meta = (over: Partial<ReportMeta> = {}): ReportMeta => ({
  entity: "pbs", grain: "DAILY", statuses: ["APPROVED", "CORRECTED", "LOCKED"], date_from: "2026-01-04", date_to: "2026-01-10",
  aggregation: "SUM_OF_FEEDER_ENTRIES", range_capped_to: null, note: null, eligibility_policy_version: 1, statuses_overridden: false,
  warnings: ["MW values are instantaneous readings; no energy (MWh) is derived."], ...over,
});
const page = <T,>(items: T[], m: ReportMeta = meta()): ReportPage<T> => ({ meta: m, items, total: items.length, limit: 25, offset: 0 });
const daily: DailyRow = {
  entity_id: 1, entity_code: "PA", entity_name: "PBS A", entry_date: "2026-01-10", hours_reporting: 24, entries_count: 48,
  received_from_grid_avg_mw: "10.500", received_from_grid_peak_mw: "12.000", local_generation_avg_mw: null, local_generation_peak_mw: null,
  loadshed_avg_mw: "0.000", loadshed_peak_mw: "0.000", loss_avg_mw: null, loss_peak_mw: null, entered_demand_avg_mw: null, entered_demand_peak_mw: null,
  official_demand_avg_mw: null, peak_demand_mw: "215.000", peak_demand_hour: 19, demand_hours_complete: 1, demand_hours_incomplete: 23,
};
const completeness: CompletenessRow = { entity_id: 1, entity_code: "PA", entity_name: "PBS A", expected_periods: 0, present_periods: 0, any_status_periods: 0, completeness_pct: null };

function setup(overrides: Record<string, unknown> = {}, role = "PBS_REPORT_VIEWER", extra: Record<string, unknown> = {}) {
  const reports = {
    pbs: vi.fn().mockResolvedValue(page([daily])), grids: vi.fn(), zones: vi.fn(),
    completeness: vi.fn().mockResolvedValue(page([completeness], meta({ range_capped_to: "2026-01-09", note: "The current day and the future are excluded." }))),
    missing: vi.fn().mockResolvedValue(page([])), dataQuality: vi.fn().mockResolvedValue(page([])), ...overrides,
  };
  renderWithProviders(<ReportsPage />, { user: makeUser(role as Parameters<typeof makeUser>[0]), api: fakeApi({ reports, ...extra }) });
  return reports;
}

describe("ReportsPage", () => {
  it("downloads the WHOLE report as Excel/PDF from the server with the screen's filters", async () => {
    const exportFile = vi.fn().mockResolvedValue({ blob: new Blob(["x"]), filename: "bpms-pbs-daily.xlsx" });
    const createUrl = vi.fn().mockReturnValue("blob:test");
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() });
    setup({ exportFile });
    await userEvent.click(await screen.findByRole("button", { name: "Download full report (Excel)" }));
    await waitFor(() => expect(exportFile).toHaveBeenCalledTimes(1));
    expect(exportFile.mock.calls[0]?.[0]).toMatchObject({ entity: "pbs", format: "xlsx", grain: "DAILY" });
    expect(createUrl).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Download full report (PDF)" }));
    await waitFor(() => expect(exportFile.mock.calls[1]?.[0]).toMatchObject({ format: "pdf" }));
  });

  it("shows the server's message when an export is refused", async () => {
    setup({ exportFile: vi.fn().mockRejectedValue(new Error("boom")) });
    await userEvent.click(await screen.findByRole("button", { name: "Download full report (Excel)" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("always shows which statuses were counted and the server's caveats", async () => {
    setup();
    expect(await screen.findByText(/APPROVED, CORRECTED, LOCKED/)).toBeInTheDocument();
    expect(screen.getByText(/no energy \(MWh\) is derived/)).toBeInTheDocument();
  });

  it("shows gaps as a dash, never as zero, and exports exactly the rows on screen", async () => {
    setup();
    const row = (await screen.findByText("PA")).closest("tr") as HTMLElement;
    expect(within(row).getAllByText("\u2014").length).toBeGreaterThanOrEqual(4);   // local generation and demand are missing
    expect(within(row).getByText("10.500")).toBeInTheDocument();
    expect(screen.getByText(/Exports the 1 row\(s\) shown on this page only/)).toBeInTheDocument();
  });

  it("explains an over-long hourly range and does not call the API for it", async () => {
    const reports = setup();
    await screen.findByText("PA");
    expect(reports.pbs).toHaveBeenCalledTimes(1);
    await userEvent.selectOptions(screen.getByLabelText("Detail"), "HOURLY");
    await waitFor(() => expect(reports.pbs).toHaveBeenCalledTimes(2)); // a new grain is a legitimate new request
    const before = reports.pbs.mock.calls.length;
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-01-01" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-03-01" } });
    expect((await screen.findAllByText(/At most 31 days/)).length).toBeGreaterThan(0);
    expect(reports.pbs).toHaveBeenCalledTimes(before); // nothing was requested for the invalid range
    expect(reports.pbs.mock.calls.some((c) => (c[0] as { date_to?: string }).date_to === "2026-03-01")).toBe(false);
  });

  it("shows an empty state when nothing matches", async () => {
    setup({ pbs: vi.fn().mockResolvedValue(page<DailyRow>([])) });
    expect(await screen.findByText("No entries with the selected statuses in this period.")).toBeInTheDocument();
  });

  it("sends the chosen statuses, and none when the server default is wanted", async () => {
    const reports = setup();
    await screen.findByText("PA");
    // null (not a list) = "use the server default"; buildQuery drops it from the URL (see lib/reports.test.ts)
    expect((reports.pbs.mock.calls[0]?.[0] as { status?: unknown }).status ?? null).toBeNull();
    await userEvent.click(screen.getByLabelText("DRAFT"));
    await waitFor(() => expect(reports.pbs.mock.calls.at(-1)?.[0]).toMatchObject({ status: ["DRAFT"] }));
  });

  it("completeness with nothing expected shows a dash and the range note", async () => {
    setup();
    await userEvent.click(screen.getByRole("tab", { name: "Completeness" }));
    const row = (await screen.findByText("PA")).closest("tr") as HTMLElement;
    expect(within(row).getByText("\u2014")).toBeInTheDocument();                 // 0 expected hours: no percentage is invented
    expect(screen.getByText(/Evaluated up to 2026-01-09/)).toBeInTheDocument();
  });

  it("names the eligibility policy version and says when the ticked statuses differ from it (D-02)", async () => {
    setup();
    expect(await screen.findByText(/Eligibility policy v1\./)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /entry eligibility policy/i })).toBeNull();     // not for a report viewer
  });

  it("says when a report counted other statuses than the policy", async () => {
    setup({ pbs: vi.fn().mockResolvedValue(page([daily], meta({ eligibility_policy_version: 4, statuses_overridden: true }))) });
    expect(await screen.findByText(/Eligibility policy v4; this report counts the statuses you chose/)).toBeInTheDocument();
  });

  it("shows the policy card to a Super Admin", async () => {
    const get = vi.fn().mockReturnValue(new Promise(() => {}));
    setup({}, "SUPER_ADMIN", { eligibility: { get, create: vi.fn(), cancel: vi.fn() } });
    expect(await screen.findByRole("heading", { name: /entry eligibility policy/i })).toBeInTheDocument();
    expect(get).toHaveBeenCalled();
  });

  it("shows the TOU breakdown with the pinned holiday revision, the versions used and the caveats", async () => {
    const touPage: TouReportPage = {
      meta: { entity: "grid", grain: "HOUR_OF_DAY", statuses: ["APPROVED"], eligibility_policy_version: 1, statuses_overridden: false, date_from: "2026-01-04",
        date_to: "2026-01-10", holiday_calendar_revision: 4, holiday_calendar_is_current: false, tou_schedule_version_ids: [3],
        buckets: ["PEAK", "OFF_PEAK", "SUPER_OFF_PEAK", "MIXED", "UNCLASSIFIED"], warnings: ["MIXED hours are never allocated to a category."] },
      items: [{ entity_id: 1, entity_code: "G1", entity_name: "Grid 1", period_date: null, hour_of_day: 18, day_type: "NORMAL", bucket: "UNCLASSIFIED",
        hours_count: 7, entries_count: 7, holiday_fallback_hours: 0, received_from_grid_avg_mw: "10.000", received_from_grid_max_mw: "12.000",
        local_generation_avg_mw: null, local_generation_max_mw: null, loadshed_avg_mw: null, loadshed_max_mw: null, loss_avg_mw: null, loss_max_mw: null,
        entered_demand_avg_mw: null, entered_demand_max_mw: null, official_demand_avg_mw: null, peak_demand_mw: null, peak_demand_date: null,
        peak_demand_hour: null, demand_hours_complete: 0, demand_hours_incomplete: 7 }],
      total: 1, limit: 25, offset: 0,
    };
    const tou = vi.fn().mockResolvedValue(touPage);
    setup({ tou });
    await userEvent.click(screen.getByRole("tab", { name: "Time of use" }));
    await userEvent.selectOptions(screen.getByLabelText("Report on"), "grids");
    await userEvent.selectOptions(screen.getByLabelText("Breakdown"), "HOUR_OF_DAY");
    const table = await screen.findByRole("table", { name: /Time-of-use grids report, hour-of-day/ });
    const row = within(table).getByText("G1").closest("tr") as HTMLElement;
    expect(within(row).getByText("No TOU schedule")).toBeInTheDocument();
    expect(within(row).getByText("18:00")).toBeInTheDocument();
    expect(screen.getByText(/Holiday calendar revision 4 \(not the current revision\)/)).toBeInTheDocument();
    expect(screen.getByText(/TOU schedule versions used: #3/)).toBeInTheDocument();
    expect(screen.getByText(/never allocated/)).toBeInTheDocument();
    expect(tou).toHaveBeenLastCalledWith(expect.objectContaining({ entity: "grid", grain: "HOUR_OF_DAY" }));
  });

  it("offers a monthly entity report and never renders old rows with the new grain's columns", async () => {
    let release: (v: unknown) => void = () => undefined;
    const monthly = { ...daily, month: "2026-01-01", days_reporting: 7, hours_reporting: 168, received_from_grid_max_mw: "12.000",
      local_generation_max_mw: null, loadshed_max_mw: null, loss_max_mw: null, entered_demand_max_mw: null, peak_demand_date: "2026-01-08" };
    const pbs = vi.fn().mockImplementation(({ grain }: { grain: string }) => (grain === "MONTHLY"
      ? new Promise((resolve) => { release = () => resolve(page([monthly], meta({ grain: "MONTHLY" }))); })
      : Promise.resolve(page([daily]))));
    setup({ pbs });
    await screen.findByRole("table", { name: "Daily pbs report" });
    await userEvent.selectOptions(screen.getByLabelText("Detail"), "MONTHLY");
    await waitFor(() => expect(pbs).toHaveBeenLastCalledWith(expect.objectContaining({ grain: "MONTHLY" })));
    expect(screen.getByRole("table", { name: "Daily pbs report" })).toBeInTheDocument();   // old rows, old columns, no crash
    release(undefined);
    const table = await screen.findByRole("table", { name: "Monthly pbs report" });
    expect(within(table).getByText("2026-01")).toBeInTheDocument();
    expect(within(table).getByText("2026-01-08")).toBeInTheDocument();
  });
});

describe("ReportsPage: Missing data opens Hourly entry (HE-1)", () => {
  const missing: MissingRow = {
    entry_date: "2026-11-01", pbs_id: 7, pbs_code: "PA", grid_id: 3, grid_code: "G1", feeder_id: 40, feeder_code: "F1", period_minutes: 60,
    periods_expected: 24, periods_present: 21, periods_missing: 3, missing_periods: [9, 10, 11], missing_periods_compact: "08:00-11:00",
    periods_in_other_statuses: 0,
  };

  it("gives an account that can enter values an Enter link to the feeder's missing hours", async () => {
    setup({ missing: vi.fn().mockResolvedValue(page([missing])) }, "PBS_OPERATOR");
    await userEvent.click(await screen.findByRole("tab", { name: "Missing data" }));
    const link = await screen.findByRole("link", { name: "Enter missing values for PA F1 on 2026-11-01" });
    expect(link).toHaveAttribute("href", "/entries/enter?pbs=7&grid=3&feeder=40&date=2026-11-01&from=8&to=10&status=NEEDS");
    expect(screen.getByRole("columnheader", { name: "Action" })).toBeInTheDocument();
  });

  it("shows a report viewer the same rows without the Action column", async () => {
    setup({ missing: vi.fn().mockResolvedValue(page([missing])) }, "PBS_REPORT_VIEWER");
    await userEvent.click(await screen.findByRole("tab", { name: "Missing data" }));
    expect(await screen.findByText("08:00-11:00")).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Action" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Enter missing values/ })).not.toBeInTheDocument();
  });
});

describe("ReportsPage: Zone / PBS / Grid / Feeder and hour filters (REP-2)", () => {
  const list = <T,>(items: T[]) => vi.fn().mockResolvedValue({ items, total: items.length, limit: 200, offset: 0 });
  function setupFilters(user: CurrentUser, opts: { route?: string; pbs?: Pbs[]; pbsReport?: ReturnType<typeof vi.fn> } = {}) {
    const zonesList = list([{ id: 1, code: "Z1", name: "Zone 1" } as Zone, { id: 2, code: "Z2", name: "Zone 2" } as Zone]);
    const reports = {
      pbs: opts.pbsReport ?? vi.fn().mockResolvedValue(page([daily])), grids: vi.fn(), zones: vi.fn(),
      completeness: vi.fn().mockResolvedValue(page([])), missing: vi.fn().mockResolvedValue(page([])),
      dataQuality: vi.fn().mockResolvedValue(page([])), exportFile: vi.fn().mockResolvedValue({ blob: new Blob(["x"]), filename: "f.xlsx" }),
    };
    renderWithProviders(<ReportsPage />, {
      user, route: opts.route ?? "/reports",
      api: fakeApi({
        reports, zones: { list: zonesList },
        pbs: { list: list(opts.pbs ?? [{ id: 7, zone_id: 1, code: "PA", name: "PBS A" } as Pbs, { id: 8, zone_id: 2, code: "PB", name: "PBS B" } as Pbs]) },
        grids: { list: list([{ id: 1, code: "G1", name: "Grid 1" } as Grid, { id: 2, code: "G2", name: "Grid 2" } as Grid]) },
        feeders: { list: list([{ id: 40, grid_id: 1, code: "F1", name: "Feeder 1" } as Feeder, { id: 41, grid_id: 2, code: "F2", name: "Feeder 2" } as Feeder]) },
      }),
    });
    return { reports, zonesList };
  }
  const lastCall = (fn: ReturnType<typeof vi.fn>) => fn.mock.calls.at(-1)?.[0] as Record<string, unknown>;

  it("offers an ALL-scope account a Zone, which narrows the PBS list and is sent to the server", async () => {
    const { reports } = setupFilters(makeUser("SUPER_ADMIN"));
    const zone = await screen.findByLabelText("Zone");
    await waitFor(() => expect(within(zone).getByRole("option", { name: "Z2 – Zone 2" })).toBeInTheDocument());
    await userEvent.selectOptions(zone, "2");
    await waitFor(() => expect(lastCall(reports.pbs)).toMatchObject({ zone_id: 2, pbs_id: null, offset: 0 }));
    const pbs = screen.getByLabelText("PBS");
    expect(within(pbs).queryByRole("option", { name: "PA – PBS A" })).not.toBeInTheDocument();
    expect(within(pbs).getByRole("option", { name: "PB – PBS B" })).toBeInTheDocument();
  });

  it("never offers a PBS account a Zone, never asks for Zones, and says its totals cover only its PBS", async () => {
    const { zonesList } = setupFilters(makeUser("PBS_REPORT_VIEWER"), { pbs: [{ id: 7, zone_id: 1, code: "PA", name: "PBS A" } as Pbs] });
    expect(await screen.findByLabelText("Grid")).toBeInTheDocument();
    expect(screen.queryByLabelText("Zone")).not.toBeInTheDocument();
    expect(zonesList).not.toHaveBeenCalled();
    expect(screen.getByText(/Grid and Zone figures include only your PBS's feeders/)).toBeInTheDocument();
  });

  it("offers a granted report viewer a Zone only when its PBS lie in more than one Zone", async () => {
    const granted = { ...makeUser("REB_REPORT_VIEWER", null), scope: "GRANTED" as const };
    setupFilters(granted, { pbs: [{ id: 7, zone_id: 1, code: "PA", name: "PBS A" } as Pbs, { id: 8, zone_id: 2, code: "PB", name: "PBS B" } as Pbs] });
    expect(await screen.findByLabelText("Zone")).toBeInTheDocument();
    expect(screen.getByText(/only the feeders of the PBS granted to you/)).toBeInTheDocument();
  });

  it("hides the Zone from a granted report viewer whose PBS share one Zone", async () => {
    const granted = { ...makeUser("REB_REPORT_VIEWER", null), scope: "GRANTED" as const };
    const { zonesList } = setupFilters(granted, { pbs: [{ id: 7, zone_id: 1, code: "PA", name: "PBS A" } as Pbs] });
    await waitFor(() => expect(within(screen.getByLabelText("PBS")).getByRole("option", { name: "PA – PBS A" })).toBeInTheDocument());
    expect(screen.queryByLabelText("Zone")).not.toBeInTheDocument();
    expect(zonesList).not.toHaveBeenCalled();
  });

  it("sends Grid, Feeder and hours to the report and the full download, and Clear filters removes them", async () => {
    const createUrl = vi.fn().mockReturnValue("blob:test");
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() });
    const { reports } = setupFilters(makeUser("PBS_ADMIN"));
    const clear = await screen.findByRole("button", { name: "Clear filters" });
    expect(clear).toBeDisabled();
    expect(screen.getByText(/No filters: everything you may read/)).toBeInTheDocument();
    const feeder = screen.getByLabelText("Feeder");
    await waitFor(() => expect(within(feeder).getByRole("option", { name: "G2 / F2" })).toBeInTheDocument());
    await userEvent.selectOptions(feeder, "41");
    await userEvent.selectOptions(screen.getByLabelText("Grid"), "1");   // F2 is on G2: dropped
    await userEvent.selectOptions(screen.getByLabelText("Hour"), "17");
    await userEvent.selectOptions(screen.getByLabelText("Up to hour"), "23");
    await waitFor(() => expect(lastCall(reports.pbs)).toMatchObject({ grid_id: 1, feeder_id: null, hour_from: 17, hour_to: 23 }));
    expect(screen.getByText(/cover the selected hours only/)).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Download full report (Excel)" }));
    await waitFor(() => expect(reports.exportFile).toHaveBeenCalledTimes(1));
    expect(lastCall(reports.exportFile)).toMatchObject({ grid_id: 1, hour_from: 17, hour_to: 23, format: "xlsx" });
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(lastCall(reports.pbs)).toMatchObject({ grid_id: null, feeder_id: null, hour_from: null, hour_to: null }));
    expect(screen.getByRole("button", { name: "Clear filters" })).toBeDisabled();
  });

  it("opens a bookmarked report with its tab and filters from the address", async () => {
    const { reports } = setupFilters(makeUser("SUPER_ADMIN"), { route: "/reports?tab=missing&zone=2&grid=1&hour_from=8&hour_to=9&from=2026-01-01&to=2026-01-05&status=APPROVED" });
    await waitFor(() => expect(reports.missing).toHaveBeenCalled());
    expect(lastCall(reports.missing)).toMatchObject({ zone_id: 2, grid_id: 1, hour_from: 8, hour_to: 9, date_from: "2026-01-01", date_to: "2026-01-05", status: ["APPROVED"] });
    expect(reports.pbs).not.toHaveBeenCalled();
    expect(screen.getByRole("tab", { name: "Missing data" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByLabelText("Hour")).toHaveValue("8");
  });

  it("calls the highest value inside an hour filter 'Highest in selected hours', never peak demand (REP-2-Q1)", async () => {
    const windowed = page([daily], meta({ filters: { zone_id: null, pbs_id: null, grid_id: null, feeder_id: null, hour_from: 17, hour_to: 23 } }));
    setupFilters(makeUser("PBS_REPORT_VIEWER"), { pbsReport: vi.fn().mockResolvedValue(windowed), route: "/reports?hour_from=17&hour_to=23" });
    expect(await screen.findByRole("columnheader", { name: "Highest in selected hours (MW, official)" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Hour of highest" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Peak demand (MW, official)" })).not.toBeInTheDocument();
  });
});

describe("ReportsPage: Feeder level and Whole period (REP-2 R-3)", () => {
  const period: PeriodRow = {
    entity_id: 40, entity_code: "F1", entity_name: "Feeder 1", days_reporting: 7, hours_reporting: 160, entries_count: 160,
    received_from_grid_avg_mw: "10.500", received_from_grid_max_mw: "12.000", local_generation_avg_mw: null, local_generation_max_mw: null,
    loadshed_avg_mw: null, loadshed_max_mw: null, loss_avg_mw: null, loss_max_mw: null, entered_demand_avg_mw: null, entered_demand_max_mw: null,
    official_demand_avg_mw: null, peak_demand_mw: "215.000", peak_demand_date: "2026-01-08", peak_demand_hour: 19, demand_hours_complete: 1, demand_hours_incomplete: 159,
  };

  it("reports per feeder through the feeder endpoint and shows one whole-period row each", async () => {
    const feeders = vi.fn().mockResolvedValue(page([period], meta({ entity: "feeder", grain: "PERIOD" })));
    renderWithProviders(<ReportsPage />, {
      user: makeUser("PBS_REPORT_VIEWER"), route: "/reports?entity=feeders&grain=PERIOD",
      api: fakeApi({ reports: { pbs: vi.fn(), grids: vi.fn(), zones: vi.fn(), feeders } }),
    });
    expect(await screen.findByRole("cell", { name: "F1" })).toBeInTheDocument();
    expect(feeders.mock.calls[0]?.[0]).toMatchObject({ grain: "PERIOD" });
    expect(screen.getByRole("columnheader", { name: "Days reporting" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Month" })).not.toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "2026-01-08" })).toBeInTheDocument();   // the peak's date
    expect(screen.getByLabelText("Report on")).toHaveValue("feeders");
    expect(screen.getByLabelText("Detail")).toHaveValue("PERIOD");
  });

  it("offers Feeder and Whole period in the selectors", async () => {
    setup();
    const on = await screen.findByLabelText("Report on");
    expect(within(on).getByRole("option", { name: "Feeder" })).toBeInTheDocument();
    expect(within(screen.getByLabelText("Detail")).getByRole("option", { name: "Whole period (one row each)" })).toBeInTheDocument();
  });
});

describe("ReportsPage: full downloads on every tab (REP-2 R-4)", () => {
  const download = () => {
    Object.assign(URL, { createObjectURL: vi.fn().mockReturnValue("blob:test"), revokeObjectURL: vi.fn() });
    return vi.fn().mockResolvedValue({ blob: new Blob(["x"]), filename: "f" });
  };
  const missingRow: MissingRow = {
    entry_date: "2026-01-09", pbs_id: 7, pbs_code: "PA", grid_id: 3, grid_code: "G1", feeder_id: 40, feeder_code: "F1",
    period_minutes: 60, periods_expected: 24, periods_present: 22, periods_missing: 2, missing_periods: [9, 10],
    missing_periods_compact: "08:00-10:00", periods_in_other_statuses: 0,
  };

  it("downloads the whole Missing data report as CSV with the filters from the address", async () => {
    const exportFile = download();
    setup({ exportFile, missing: vi.fn().mockResolvedValue(page([missingRow])) }, "PBS_REPORT_VIEWER");
    await userEvent.click(await screen.findByRole("tab", { name: "Missing data" }));
    await userEvent.click(await screen.findByRole("button", { name: "Download full report (CSV)" }));
    await waitFor(() => expect(exportFile).toHaveBeenCalledTimes(1));
    expect(exportFile.mock.calls[0]?.[0]).toMatchObject({ kind: "missing", format: "csv" });
    expect(exportFile.mock.calls[0]?.[0]).not.toHaveProperty("grain", "DAILY");
    expect(screen.getAllByText(/Up to 200,000 rows in CSV, 20,000 in Excel and 5,000 in PDF/).length).toBeGreaterThan(0);
  });

  it("names the TOU breakdown, the completeness grouping and the quality report in their downloads", async () => {
    const exportFile = download();
    const tou: TouReportPage = {
      meta: { entity: "zone", grain: "HOUR_OF_DAY", statuses: ["APPROVED"], eligibility_policy_version: 1, statuses_overridden: false, date_from: "2026-01-04", date_to: "2026-01-10", holiday_calendar_revision: 2, holiday_calendar_is_current: true, tou_schedule_version_ids: [], buckets: [], warnings: [] },
      items: [], total: 0, limit: 25, offset: 0,
    };
    renderWithProviders(<ReportsPage />, {
      user: makeUser("PBS_REPORT_VIEWER"), route: "/reports?tab=tou&entity=zones&tou_grain=HOUR_OF_DAY&grid=3",
      api: fakeApi({ reports: { tou: vi.fn().mockResolvedValue({ ...tou, items: [{ entity_id: 1, entity_code: "Z1", entity_name: "Zone 1", period_date: null, hour_of_day: 8, day_type: "NORMAL", bucket: "PEAK", hours_count: 1, entries_count: 1, holiday_fallback_hours: 0, received_from_grid_avg_mw: "1.000", received_from_grid_max_mw: "1.000", local_generation_avg_mw: null, local_generation_max_mw: null, loadshed_avg_mw: null, loadshed_max_mw: null, loss_avg_mw: null, loss_max_mw: null, entered_demand_avg_mw: null, entered_demand_max_mw: null, official_demand_avg_mw: null, peak_demand_mw: null, peak_demand_date: null, peak_demand_hour: null, demand_hours_complete: 0, demand_hours_incomplete: 1 }], total: 1 }), exportFile } }),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Download full report (Excel)" }));
    await waitFor(() => expect(exportFile).toHaveBeenCalledTimes(1));
    expect(exportFile.mock.calls[0]?.[0]).toMatchObject({ kind: "tou", entity: "zone", tou_grain: "HOUR_OF_DAY", grid_id: 3, format: "xlsx" });
    expect(exportFile.mock.calls[0]?.[0]).not.toHaveProperty("grain", "HOUR_OF_DAY");
  });

  it("offers full downloads on Completeness and Data quality too", async () => {
    const exportFile = download();
    setup({ exportFile, dataQuality: vi.fn().mockResolvedValue(page([{ ...completeness, total_entries: 1, eligible_entries: 1, status_counts: {}, eligible_null_counts: {}, revised_entries: 0, completeness_pct: "50.00" }])) });
    await userEvent.click(await screen.findByRole("tab", { name: "Completeness" }));
    await userEvent.selectOptions(screen.getByLabelText("Group by"), "zone");
    await userEvent.click(await screen.findByRole("button", { name: "Download full report (PDF)" }));
    await waitFor(() => expect(exportFile.mock.calls.at(-1)?.[0]).toMatchObject({ kind: "completeness", group_by: "zone", format: "pdf" }));
    await userEvent.click(screen.getByRole("tab", { name: "Data quality" }));
    await userEvent.click(await screen.findByRole("button", { name: "Download full report (CSV)" }));
    await waitFor(() => expect(exportFile.mock.calls.at(-1)?.[0]).toMatchObject({ kind: "quality", format: "csv" }));
  });
});

describe("ReportsPage: Late entries (REP-2 R-7)", () => {
  const late: LateRow = {
    entry_date: "2026-01-09", pbs_id: 7, pbs_code: "PA", pbs_name: "PBS A", entries: 4, entries_not_judged: 1, late_first_recordings: 2,
    late_pct: "66.67", late_edits: 1, latest_late_at: "2026-01-09T12:00:00+06:00", late_reasons: ["newest reason", "older reason"],
  };
  const lateMeta = meta({ grain: "LATE", aggregation: "COUNT_OF_WRITES", statuses: ["DRAFT", "SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"], warnings: ["Entries recorded before lateness was tracked are counted as not judged."] });

  it("shows late writes per PBS and day to an account with entries:read, and downloads them in full", async () => {
    Object.assign(URL, { createObjectURL: vi.fn().mockReturnValue("blob:test"), revokeObjectURL: vi.fn() });
    const exportFile = vi.fn().mockResolvedValue({ blob: new Blob(["x"]), filename: "f" });
    const lateFn = vi.fn().mockResolvedValue(page([late], lateMeta));
    setup({ late: lateFn, exportFile }, "PBS_REPORT_VIEWER");
    await userEvent.click(await screen.findByRole("tab", { name: "Late entries" }));
    const table = await screen.findByRole("table", { name: "Late entries by PBS and day" });
    const row = within(table).getByRole("row", { name: /PA/ });
    expect(row).toHaveTextContent("66.67");
    expect(row).toHaveTextContent("newest reason | older reason");
    expect(screen.getByText(/Entries recorded before lateness was tracked/)).toBeInTheDocument();
    expect(screen.getByText(/None ticked: Late entries counts every status/)).toBeInTheDocument();
    expect(lateFn).toHaveBeenCalledWith(expect.objectContaining({ date_from: expect.any(String), limit: 25, offset: 0 }));
    expect(lateFn.mock.calls[0]?.[0].status ?? undefined).toBeUndefined();   // none ticked: nothing sent (null and undefined are dropped), the server counts every status
    await userEvent.click(screen.getByRole("button", { name: "Download full report (CSV)" }));
    await waitFor(() => expect(exportFile).toHaveBeenCalledWith(expect.objectContaining({ kind: "late", format: "csv" })));
  });

  it("is not offered without entries:read, even from a Late entries address (the server refuses it too)", async () => {
    const late = vi.fn();
    const pbs = vi.fn().mockResolvedValue(page([daily]));
    renderWithProviders(<ReportsPage />, {
      user: makeUser("REB_REPORT_VIEWER", null), route: "/reports?tab=late",
      api: fakeApi({ reports: { pbs, grids: vi.fn(), zones: vi.fn(), late, completeness: vi.fn(), missing: vi.fn(), dataQuality: vi.fn() } }),
    });
    expect(await screen.findByRole("tab", { name: "PBS / Grid / Zone", selected: true })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Late entries" })).not.toBeInTheDocument();
    expect(late).not.toHaveBeenCalled();
  });
});
