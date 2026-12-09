import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CompletenessRow, DailyRow, ReportMeta, ReportPage } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ReportsPage } from "./ReportsPage";

const meta = (over: Partial<ReportMeta> = {}): ReportMeta => ({
  entity: "pbs", grain: "DAILY", statuses: ["APPROVED", "CORRECTED", "LOCKED"], date_from: "2026-01-04", date_to: "2026-01-10",
  aggregation: "SUM_OF_FEEDER_ENTRIES", range_capped_to: null, note: null, eligibility_policy_version: 1, statuses_overridden: false,
  warnings: ["Feeder entries are summed as independent contributions; this is unconfirmed (open decision #4)."], ...over,
});
const page = <T,>(items: T[], m: ReportMeta = meta()): ReportPage<T> => ({ meta: m, items, total: items.length, limit: 25, offset: 0 });
const daily: DailyRow = {
  entity_id: 1, entity_code: "PA", entity_name: "PBS A", entry_date: "2026-01-10", hours_reporting: 24, entries_count: 48,
  received_from_grid_avg_mw: "10.500", received_from_grid_peak_mw: "12.000", local_generation_avg_mw: null, local_generation_peak_mw: null,
  loadshed_avg_mw: "0.000", loadshed_peak_mw: "0.000", loss_avg_mw: null, loss_peak_mw: null, entered_demand_avg_mw: null, entered_demand_peak_mw: null,
};
const completeness: CompletenessRow = { entity_id: 1, entity_code: "PA", entity_name: "PBS A", expected_hours: 0, present_hours: 0, any_status_hours: 0, completeness_pct: null };

function setup(overrides: Record<string, unknown> = {}, role = "REPORT_VIEWER", extra: Record<string, unknown> = {}) {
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
    expect(screen.getByText(/open decision #4/)).toBeInTheDocument();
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
});
