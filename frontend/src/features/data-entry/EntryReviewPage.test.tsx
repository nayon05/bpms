import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { Entry, Feeder, Grid, Page, Pbs, Zone } from "../../api/types";
import { makeUser, type RoleName } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { EntryReviewPage } from "./EntryReviewPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const entry = (id: number, hour: number, status: string, version = 3, received: string | null = "10.000"): Entry => ({
  id, assignment_id: 1, feeder_id: 1, pbs_id: 7, entry_date: "2026-01-10", entry_hour: hour,
  received_from_grid_mw: received, local_generation_mw: null, loadshed_mw: null, demand_mw: null, loss_mw: null, demand_source: "DERIVED", status, version,
  entered_by: 1, updated_by: 1, submitted_by: null, submitted_at: null, approved_by: null, approved_at: null, created_at: "", updated_at: "",
});
const ENTRIES = [entry(1, 0, "DRAFT"), entry(2, 1, "SUBMITTED"), entry(3, 2, "APPROVED"), entry(4, 3, "SUBMITTED", 5)];

function setup(role: RoleName, transition = vi.fn().mockResolvedValue({}), revisions = vi.fn().mockResolvedValue([])) {
  const api = fakeApi({
    pbs: { list: vi.fn().mockResolvedValue(page([{ id: 7, code: "PA", name: "PBS A" } as Pbs])) },
    feeders: { list: vi.fn().mockResolvedValue(page([{ id: 1, grid_id: 1, code: "F1", name: "Feeder 1", is_active: true } as Feeder])) },
    grids: { list: vi.fn().mockResolvedValue(page([{ id: 1, code: "G1", name: "Grid 1" } as Grid])) },
    entries: { list: vi.fn().mockResolvedValue(page(ENTRIES)), transition, revisions },
  });
  renderWithProviders(<EntryReviewPage />, { user: makeUser(role), api });
  return { api, transition, revisions };
}
// The period label of a row in the results table (the hour filter's options show the same text).
const rowFor = async (hour: string) => within((await within(await screen.findByRole("table")).findByText(hour)).closest("tr") as HTMLElement);

describe("EntryReviewPage", () => {
  it("offers only the actions the role may attempt (UX; the server still decides)", async () => {
    setup("PBS_OPERATOR");
    expect((await rowFor("00:00")).getByRole("button", { name: "Submit" })).toBeInTheDocument();
    expect((await rowFor("01:00")).queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect((await rowFor("02:00")).queryByRole("button", { name: "Lock" })).not.toBeInTheDocument();
  });

  it("shows approval, correction and lock actions to an admin", async () => {
    setup("PBS_ADMIN");
    expect((await rowFor("01:00")).getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect((await rowFor("01:00")).getByRole("button", { name: "Return to draft" })).toBeInTheDocument();
    const approved = await rowFor("02:00");
    expect(approved.getByRole("button", { name: "Correct" })).toBeInTheDocument();
    expect(approved.getByRole("button", { name: "Lock" })).toBeInTheDocument();
  });

  it("always states the separation-of-duties rule (D-03), whatever the policy flags say", async () => {
    setup("PBS_ADMIN");
    expect(await screen.findByText(/must be approved by a different person than the one who submitted it/i)).toBeInTheDocument();
    expect(screen.getByText(/someone other than the person who corrected it/i)).toBeInTheDocument();
  });

  it("approves with the entry's current version", async () => {
    const { transition } = setup("PBS_ADMIN");
    await userEvent.click((await rowFor("01:00")).getByRole("button", { name: "Approve" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(transition).toHaveBeenCalledWith(2, { action: "APPROVE", version: 3 }));
  });

  it("will not return an entry to draft without a reason", async () => {
    const { transition } = setup("PBS_ADMIN");
    await userEvent.click((await rowFor("01:00")).getByRole("button", { name: "Return to draft" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Return to draft" }));
    expect(await within(dialog).findByText(/Give a reason/)).toBeInTheDocument();
    expect(transition).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByLabelText("Reason"), "check the feeder meter");
    await userEvent.click(within(dialog).getByRole("button", { name: "Return to draft" }));
    await waitFor(() => expect(transition).toHaveBeenCalledWith(2, { action: "RETURN", version: 3, reason: "check the feeder meter" }));
  });

  it("requires a changed value for a correction and sends only what changed", async () => {
    const { transition } = setup("PBS_ADMIN");
    await userEvent.click((await rowFor("02:00")).getByRole("button", { name: "Correct" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Reason"), "meter re-read");
    await userEvent.click(within(dialog).getByRole("button", { name: "Correct" }));
    expect(await within(dialog).findByText(/Change at least one value/)).toBeInTheDocument();
    expect(transition).not.toHaveBeenCalled();
    const received = within(dialog).getByLabelText(/Received from grid/);
    await userEvent.clear(received);
    await userEvent.type(received, "10.5");
    await userEvent.click(within(dialog).getByRole("button", { name: "Correct" }));
    await waitFor(() => expect(transition).toHaveBeenCalledWith(3, { action: "CORRECT", version: 3, reason: "meter re-read", values: { received_from_grid_mw: "10.5" } }));
  });

  it("explains a stale-version conflict in plain words and keeps the dialog open", async () => {
    const transition = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "The entry was modified by someone else; reload and retry"));
    setup("PBS_ADMIN", transition);
    await userEvent.click((await rowFor("01:00")).getByRole("button", { name: "Approve" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    expect(await within(dialog).findByText(/Someone else changed this entry/)).toBeInTheDocument();
    expect(dialog).toHaveAttribute("open");
  });

  it("shows the revision history as a timeline", async () => {
    const revisions = vi.fn().mockResolvedValue([
      { revision_no: 1, received_from_grid_mw: "10.000", local_generation_mw: null, loadshed_mw: null, demand_mw: null, loss_mw: null, status: "DRAFT", changed_by: 4, change_reason: null, recorded_at: "2026-01-10T01:00:00Z" },
      { revision_no: 2, received_from_grid_mw: "11.000", local_generation_mw: null, loadshed_mw: null, demand_mw: null, loss_mw: null, status: "CORRECTED", changed_by: 5, change_reason: "meter re-read", recorded_at: "2026-01-10T02:00:00Z" },
    ]);
    setup("PBS_OPERATOR", undefined, revisions);
    await userEvent.click((await rowFor("00:00")).getByRole("button", { name: "History" }));
    expect(await screen.findByText("Reason: meter re-read")).toBeInTheDocument();
    expect(screen.getByText(/Received: 10\.000 \u2192 11\.000/)).toBeInTheDocument();
  });

  it("bulk-approves the selection and reports the entries that failed", async () => {
    const transition = vi.fn().mockImplementation(async (id: number) => {
      if (id === 4) throw new ApiError(409, "conflict", "The entry was modified by someone else; reload and retry");
      return {};
    });
    setup("PBS_ADMIN", transition);
    await userEvent.click(await screen.findByLabelText(/Select G1 \/ F1 2026-01-10 01:00/));
    await userEvent.click(screen.getByLabelText(/Select G1 \/ F1 2026-01-10 03:00/));
    await userEvent.click(screen.getByRole("button", { name: "Approve (2 of 2)" }));
    expect(await screen.findByText(/1 done, 1 failed/)).toBeInTheDocument();
    expect(screen.getByText(/Someone else changed this entry/)).toBeInTheDocument();
    expect(transition).toHaveBeenCalledWith(2, { action: "APPROVE", version: 3 });
    expect(transition).toHaveBeenCalledWith(4, { action: "APPROVE", version: 5 });
  });
});

describe("EntryReviewPage: Zone, Grid and hour filters", () => {
  function setupFilters(role: RoleName) {
    const list = vi.fn().mockResolvedValue(page(ENTRIES));
    const zonesList = vi.fn().mockResolvedValue(page([{ id: 1, code: "Z1", name: "Zone 1" } as Zone, { id: 2, code: "Z2", name: "Zone 2" } as Zone]));
    const api = fakeApi({
      zones: { list: zonesList },
      pbs: { list: vi.fn().mockResolvedValue(page([{ id: 7, zone_id: 1, code: "PA", name: "PBS A" } as Pbs, { id: 8, zone_id: 2, code: "PB", name: "PBS B" } as Pbs])) },
      feeders: { list: vi.fn().mockResolvedValue(page([
        { id: 1, grid_id: 1, code: "F1", name: "Feeder 1", is_active: true } as Feeder,
        { id: 2, grid_id: 2, code: "F2", name: "Feeder 2", is_active: true } as Feeder,
      ])) },
      grids: { list: vi.fn().mockResolvedValue(page([{ id: 1, code: "G1", name: "Grid 1" } as Grid, { id: 2, code: "G2", name: "Grid 2" } as Grid])) },
      entries: { list, transition: vi.fn(), revisions: vi.fn() },
    });
    renderWithProviders(<EntryReviewPage />, { user: makeUser(role), api });
    return { list, zonesList };
  }
  const lastQuery = (list: ReturnType<typeof vi.fn>) => list.mock.calls.at(-1)?.[0] as Record<string, unknown>;

  it("lets an ALL-scope account narrow by Zone, then shows only that Zone's PBS", async () => {
    const { list } = setupFilters("SUPER_ADMIN");
    const zone = await screen.findByLabelText("Zone");
    await waitFor(() => expect(within(zone).getByRole("option", { name: "Z2 – Zone 2" })).toBeInTheDocument());
    await userEvent.selectOptions(zone, "2");
    await waitFor(() => expect(lastQuery(list)).toMatchObject({ zone_id: 2, pbs_id: null, offset: 0 }));
    const pbs = screen.getByLabelText("PBS");
    expect(within(pbs).getByRole("option", { name: "All PBS in this zone" })).toBeInTheDocument();
    expect(within(pbs).queryByRole("option", { name: /PA/ })).not.toBeInTheDocument();
    expect(within(pbs).getByRole("option", { name: "PB – PBS B" })).toBeInTheDocument();
  });

  it("never offers a PBS account a Zone choice and never asks the server for Zones", async () => {
    const { list, zonesList } = setupFilters("PBS_OPERATOR");
    await waitFor(() => expect(list).toHaveBeenCalled());
    expect(screen.queryByLabelText("Zone")).not.toBeInTheDocument();
    expect(zonesList).not.toHaveBeenCalled();
    expect(lastQuery(list)).toMatchObject({ zone_id: null });
  });

  it("filters by Grid, offers only that Grid's feeders and drops a feeder of another Grid", async () => {
    const { list } = setupFilters("PBS_ADMIN");
    const feeder = await screen.findByLabelText("Feeder");
    await waitFor(() => expect(within(feeder).getByRole("option", { name: "G2 / F2" })).toBeInTheDocument());
    await userEvent.selectOptions(feeder, "2");
    await waitFor(() => expect(lastQuery(list)).toMatchObject({ feeder_id: "2" }));
    await userEvent.selectOptions(screen.getByLabelText("Grid"), "1");
    await waitFor(() => expect(lastQuery(list)).toMatchObject({ grid_id: 1, feeder_id: null }));
    expect(within(screen.getByLabelText("Feeder")).queryByRole("option", { name: "G2 / F2" })).not.toBeInTheDocument();
    expect(within(screen.getByLabelText("Feeder")).getByRole("option", { name: "G1 / F1" })).toBeInTheDocument();
  });

  it("sends one hour or an hour range and clears the selection when the filter changes", async () => {
    const { list } = setupFilters("PBS_ADMIN");
    await userEvent.click((await rowFor("01:00")).getByRole("checkbox"));
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Hour"), "10");
    await waitFor(() => expect(lastQuery(list)).toMatchObject({ hour_from: 10, hour_to: 10, offset: 0 }));
    expect(screen.queryByText("1 selected")).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Up to hour"), "12");
    await waitFor(() => expect(lastQuery(list)).toMatchObject({ hour_from: 10, hour_to: 12 }));
    await userEvent.selectOptions(screen.getByLabelText("Hour"), "");
    await waitFor(() => expect(lastQuery(list)).toMatchObject({ hour_from: null, hour_to: null }));
    expect(screen.getByLabelText("Up to hour")).toBeDisabled();
  });
});
