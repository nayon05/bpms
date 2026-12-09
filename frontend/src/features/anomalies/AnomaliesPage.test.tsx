import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { Anomaly, Feeder, FlatRunOverview, Page, Pbs } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { AnomaliesPage } from "./AnomaliesPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const flag = (over: Partial<Anomaly> = {}): Anomaly => ({
  id: 1, pbs_id: 5, feeder_id: 9, measure: "received_from_grid_mw", rule: "SPIKE", ts_start: "2026-03-14T05:00:00+06:00",
  ts_end: "2026-03-14T05:00:00+06:00", observed: "400.000", expected: "50.000", score: "33.300", detector_version: "robust-mad-1",
  parameters: {}, detail: { direction: "high" }, status: "OPEN", reviewed_by: null, reviewed_at: null, review_note: null,
  created_at: "2026-03-15T00:00:00Z", ...over,
});
const flatRun: FlatRunOverview = {
  server_time: "2026-12-09T10:00:00+06:00", minimum: 60, maximum: 10080, default: 1440,
  current: { id: 1, version_no: 1, threshold_minutes: 1440, effective_from: "2000-01-01T00:00:00Z", reason: "Approved baseline",
    created_by: null, created_at: "2026-12-09T00:00:00Z", state: "CURRENT", cancellable: false },
  versions: [],
};
flatRun.versions = [flatRun.current];
const pbsRow = { id: 5, zone_id: 1, code: "P5", name: "Pbs Five" } as unknown as Pbs;
const pbsTwo = { id: 6, zone_id: 1, code: "P6", name: "Pbs Six" } as unknown as Pbs;
const feederRow = { id: 9, grid_id: 1, code: "F9", name: "Feeder 9", is_active: true } as Feeder;

function setup(items: Anomaly[], opts: {
  role?: Parameters<typeof makeUser>[0]; review?: ReturnType<typeof vi.fn>; list?: ReturnType<typeof vi.fn>;
  pbs?: Pbs[]; route?: string;
} = {}) {
  const list = opts.list ?? vi.fn().mockResolvedValue(page(items));
  const review = opts.review ?? vi.fn().mockResolvedValue(flag({ status: "DISMISSED" }));
  const api = fakeApi({
    anomalies: { list, review, flatRun: { get: vi.fn().mockResolvedValue(flatRun) } },
    pbs: { list: vi.fn().mockResolvedValue(page(opts.pbs ?? [pbsRow])) },
    feeders: { list: vi.fn().mockResolvedValue(page([feederRow])) },
  });
  renderWithProviders(<AnomaliesPage />, { user: makeUser(opts.role ?? "PBS_ADMIN", 5), api, route: opts.route ?? "/anomalies" });
  return { list, review };
}

describe("AnomaliesPage", () => {
  it("starts from open flags, explains they are prompts rather than errors, and describes each in plain words", async () => {
    const { list } = setup([flag()]);
    expect(await screen.findByText(/Received from grid was 400\.000 MW, higher than usual/)).toBeInTheDocument();
    expect(screen.getByText(/statistical prompts, not proof/i)).toBeInTheDocument();
    expect(screen.getByText(/hour convention/i)).toBeInTheDocument();
    expect(list).toHaveBeenCalledWith(expect.objectContaining({ status: "OPEN", limit: 25, offset: 0 }));
    expect(await screen.findByRole("cell", { name: "P5 Pbs Five" })).toBeInTheDocument(); // lookups load asynchronously
    expect(await screen.findByRole("cell", { name: "F9" })).toBeInTheDocument();
  });

  it("shows an empty state instead of a blank table", async () => {
    setup([]);
    expect(await screen.findByText("No flags match these filters.")).toBeInTheDocument();
  });

  it("shows an error state when the flags cannot be loaded", async () => {
    setup([], { list: vi.fn().mockRejectedValue(new ApiError(500, "internal_error", "Server error", "req-9")) });
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("changing a filter asks the server with the backend's parameter names and 'All' sends no status", async () => {
    const { list } = setup([flag()]);
    await screen.findByText(/higher than usual/);
    await userEvent.selectOptions(screen.getByLabelText("Status"), "ALL");
    await waitFor(() => expect(list.mock.calls.at(-1)?.[0]).not.toHaveProperty("status"));
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "FLAT_RUN");
    await userEvent.selectOptions(screen.getByLabelText("Measure"), "loadshed_mw");
    await waitFor(() => expect(list.mock.calls.at(-1)?.[0]).toMatchObject({ rule: "FLAT_RUN", measure: "loadshed_mw" }));
  });

  it("junk in the URL falls back to safe defaults", async () => {
    const { list } = setup([flag()], { route: "/anomalies?status=BOGUS&rule=x&pbs=-1&date_from=nope" });
    await screen.findByText(/higher than usual/);
    expect(list.mock.calls[0]?.[0]).toEqual({ limit: 25, offset: 0, status: "OPEN" });
  });

  it("a reversed date range is explained and never sent to the server", async () => {
    const { list } = setup([flag()], { route: "/anomalies?date_from=2026-03-05&date_to=2026-03-01" });
    expect(await screen.findByRole("alert")).toHaveTextContent(/must not be before/i);
    expect(list).not.toHaveBeenCalled();
  });

  it("only offers the PBS filter when more than one PBS is visible", async () => {
    setup([flag()]);
    await screen.findByText(/higher than usual/);
    expect(screen.queryByLabelText("PBS")).not.toBeInTheDocument();
  });

  it("a user who sees several PBS can filter by one", async () => {
    const { list } = setup([flag()], { role: "SUPER_ADMIN", pbs: [pbsRow, pbsTwo] });
    await screen.findByText(/higher than usual/);
    await userEvent.selectOptions(screen.getByLabelText("PBS"), "6");
    await waitFor(() => expect(list.mock.calls.at(-1)?.[0]).toMatchObject({ pbs_id: 6 }));
  });

  it("offers Review only with the anomaly-review permission; operators and viewers are told a reviewer is needed", async () => {
    setup([flag()], { role: "PBS_OPERATOR" });
    expect(await screen.findByText("Needs a reviewer")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /review flag/i })).not.toBeInTheDocument();
  });

  it("reviewed flags show the decision note instead of a button", async () => {
    setup([flag({ status: "DISMISSED", review_note: "meter re-read", reviewed_at: "2026-03-15T10:00:00+06:00" })]);
    expect(await screen.findByText(/meter re-read/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /review flag/i })).not.toBeInTheDocument();
  });

  it("review: nothing is preselected, both problems are shown, and nothing is sent until the form is valid", async () => {
    const { review } = setup([flag()]);
    await userEvent.click(await screen.findByRole("button", { name: "Review flag 1" }));
    const dialog = screen.getByRole("dialog", { name: "Review flag" });
    for (const r of within(dialog).getAllByRole("radio")) expect(r).not.toBeChecked();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save decision" }));
    expect(await within(dialog).findByText("Choose dismiss or confirm.")).toBeInTheDocument();
    expect(within(dialog).getByText(/at least 3 characters/)).toBeInTheDocument();
    expect(review).not.toHaveBeenCalled();
  });

  it("review: sends the chosen outcome and the trimmed note, then closes and refreshes the list", async () => {
    const { review, list } = setup([flag()]);
    await userEvent.click(await screen.findByRole("button", { name: "Review flag 1" }));
    const dialog = screen.getByRole("dialog", { name: "Review flag" });
    await userEvent.click(within(dialog).getByRole("radio", { name: /dismiss/i }));
    await userEvent.type(within(dialog).getByLabelText("Note"), "  meter re-read  ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save decision" }));
    await waitFor(() => expect(review).toHaveBeenCalledWith(1, { status: "DISMISSED", note: "meter re-read" }));
    await waitFor(() => expect(list.mock.calls.length).toBeGreaterThan(1)); // the list was refetched
    expect(await screen.findByText("Flag #1 was dismissed.")).toBeInTheDocument();
  });

  it("review: explains that confirming does not change the entry", async () => {
    setup([flag()]);
    await userEvent.click(await screen.findByRole("button", { name: "Review flag 1" }));
    const dialog = screen.getByRole("dialog", { name: "Review flag" });
    expect(within(dialog).getByText(/does not change the entry/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/decision is final/i)).toBeInTheDocument();
  });

  it("review: a 409 from someone else's earlier decision is explained and the dialog stays open", async () => {
    const review = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "This flag was already reviewed (DISMISSED)", "r1"));
    setup([flag()], { review });
    await userEvent.click(await screen.findByRole("button", { name: "Review flag 1" }));
    const dialog = screen.getByRole("dialog", { name: "Review flag" });
    await userEvent.click(within(dialog).getByRole("radio", { name: /confirm/i }));
    await userEvent.type(within(dialog).getByLabelText("Note"), "real fault");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save decision" }));
    expect(await within(dialog).findByText(/already reviewed by someone else/i)).toBeInTheDocument();
  });

  it("shows the flat-run threshold card to a super admin only (the server requires the role as well)", async () => {
    setup([flag()], { role: "SUPER_ADMIN" });
    expect(await screen.findByRole("heading", { name: /flat-run threshold/i })).toBeInTheDocument();
    expect(await screen.findByText("24 h", { selector: "strong" })).toBeInTheDocument();
  });

  it("does not show the flat-run threshold card to a PBS admin", async () => {
    setup([flag()], { role: "PBS_ADMIN" });
    await screen.findByText(/Received from grid was 400\.000 MW/);
    expect(screen.queryByRole("heading", { name: /flat-run threshold/i })).not.toBeInTheDocument();
  });
});
