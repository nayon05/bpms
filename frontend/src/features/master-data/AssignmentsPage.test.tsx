import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { AssignmentsPage } from "./AssignmentsPage";

const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 200, offset: 0 });
const grid = { id: 1, code: "G1", name: "Grid one" };
const feeder = { id: 7, grid_id: 1, code: "F7", name: "Feeder seven" };
const pbs = { id: 3, code: "P3", zone_id: 1, name: "Pbs three" };

function setup(historyFails: boolean) {
  const list = vi.fn(async (params: { feeder_id?: number | null }) => {
    if (params.feeder_id && historyFails) throw new ApiError(500, "internal_error", "Database unavailable");
    return page([]);
  });
  const api = fakeApi({
    assignments: { list },
    pbs: { list: vi.fn().mockResolvedValue(page([pbs])) },
    feeders: { list: vi.fn().mockResolvedValue(page([feeder])) },
    grids: { list: vi.fn().mockResolvedValue(page([grid])) },
  });
  renderWithProviders(<AssignmentsPage />, { user: makeUser("SUPER_ADMIN"), api });
  return list;
}

async function fillReassign() {
  await userEvent.click(await screen.findByRole("button", { name: "Reassign a feeder" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.selectOptions(within(dialog).getByLabelText("Grid"), "1");          // phase 4: grid first, then feeder
  await userEvent.selectOptions(within(dialog).getByLabelText("Feeder"), "7");
  await userEvent.selectOptions(within(dialog).getByLabelText("New PBS"), "3");
  fireEvent.change(within(dialog).getByLabelText("New assignment starts on"), { target: { value: "2026-05-01" } });
  return dialog;
}

describe("AssignmentsPage reassign dialog", () => {
  it("says no preview is available when the feeder's history cannot be loaded, and that the server still checks", async () => {
    setup(true);
    const dialog = await fillReassign();
    expect(await within(dialog).findByText("No preview available")).toBeInTheDocument();
    expect(within(dialog).getByText(/server still checks the reassignment/i)).toBeInTheDocument();
  });

  it("shows no such notice when the history loads", async () => {
    setup(false);
    const dialog = await fillReassign();
    await vi.waitFor(() => expect(within(dialog).queryByText(/Checking the feeder/)).not.toBeInTheDocument());
    expect(within(dialog).queryByText("No preview available")).not.toBeInTheDocument();
  });
});

// ---- grid-dependent feeder dropdowns (Administration UX, phase 4) --------------------------------------------
const grid2 = { id: 2, code: "G2", name: "Grid two" };
const feeder8 = { id: 8, grid_id: 2, code: "F8", name: "Feeder eight" };
const feeder9 = { id: 9, grid_id: 1, code: "F9", name: "Feeder nine" };

function setupDialogs() {
  const create = vi.fn().mockResolvedValue({});
  const reassign = vi.fn().mockResolvedValue({});
  const api = fakeApi({
    assignments: { list: vi.fn().mockResolvedValue(page([])), create, reassign },
    pbs: { list: vi.fn().mockResolvedValue(page([pbs])) },
    feeders: { list: vi.fn().mockResolvedValue(page([feeder, feeder8, feeder9])) },
    grids: { list: vi.fn().mockResolvedValue(page([grid, grid2])) },
  });
  renderWithProviders(<AssignmentsPage />, { user: makeUser("SUPER_ADMIN"), api });
  return { create, reassign };
}
const optionTexts = (select: HTMLElement) => within(select).getAllByRole("option").map((o) => o.textContent);

describe.each([
  { button: "Add assignment", pbsLabel: "PBS" },
  { button: "Reassign a feeder", pbsLabel: "New PBS" },
])("$button dialog: Grid before Feeder", ({ button }) => {
  async function open() {
    await userEvent.click(await screen.findByRole("button", { name: button }));
    const dialog = await screen.findByRole("dialog");
    await vi.waitFor(() => expect(within(dialog).getAllByRole("option", { name: /G2 \u2013 Grid two/ })).toHaveLength(1));
    return dialog;
  }

  it("keeps Feeder disabled until a grid is chosen, then lists only that grid's feeders", async () => {
    setupDialogs();
    const dialog = await open();
    const feederSelect = within(dialog).getByLabelText("Feeder");
    expect(feederSelect).toBeDisabled();
    expect(within(dialog).getByText("Choose a grid first.")).toBeInTheDocument();
    expect(optionTexts(feederSelect)).toEqual(["Select…"]);
    await userEvent.selectOptions(within(dialog).getByLabelText("Grid"), "1");
    expect(feederSelect).toBeEnabled();
    expect(optionTexts(feederSelect)).toEqual(["Select…", "G1 / F7 \u2013 Feeder seven", "G1 / F9 \u2013 Feeder nine"]);
    await userEvent.selectOptions(within(dialog).getByLabelText("Grid"), "2");
    expect(optionTexts(feederSelect)).toEqual(["Select…", "G2 / F8 \u2013 Feeder eight"]);
  });

  it("clears the chosen feeder when the grid changes to one it does not belong to (and when the grid is unset)", async () => {
    setupDialogs();
    const dialog = await open();
    const gridSelect = within(dialog).getByLabelText("Grid");
    const feederSelect = within(dialog).getByLabelText("Feeder");
    await userEvent.selectOptions(gridSelect, "1");
    await userEvent.selectOptions(feederSelect, "9");
    expect(feederSelect).toHaveValue("9");
    await userEvent.selectOptions(gridSelect, "2");
    expect(feederSelect).toHaveValue("");
    await userEvent.selectOptions(gridSelect, "1");
    await userEvent.selectOptions(feederSelect, "7");
    await userEvent.selectOptions(gridSelect, "");
    expect(feederSelect).toHaveValue("");
    expect(feederSelect).toBeDisabled();
  });
});

describe("assignment dialogs still send the same payload (grid is never sent)", () => {
  it("Add assignment", async () => {
    const { create } = setupDialogs();
    await userEvent.click(await screen.findByRole("button", { name: "Add assignment" }));
    const dialog = await screen.findByRole("dialog");
    await vi.waitFor(() => expect(within(dialog).getAllByRole("option", { name: /G2/ }).length).toBeGreaterThan(0));
    await userEvent.selectOptions(within(dialog).getByLabelText("Grid"), "2");
    await userEvent.selectOptions(within(dialog).getByLabelText("Feeder"), "8");
    await userEvent.selectOptions(within(dialog).getByLabelText("PBS"), "3");
    fireEvent.change(within(dialog).getByLabelText("Effective from"), { target: { value: "2026-05-01" } });
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await vi.waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create).toHaveBeenCalledWith({ feeder_id: 8, pbs_id: 3, effective_from: "2026-05-01", effective_to: null });
  });

  it("Add assignment refuses to save without a feeder (grid alone is not enough)", async () => {
    const { create } = setupDialogs();
    await userEvent.click(await screen.findByRole("button", { name: "Add assignment" }));
    const dialog = await screen.findByRole("dialog");
    await vi.waitFor(() => expect(within(dialog).getAllByRole("option", { name: /G2/ }).length).toBeGreaterThan(0));
    await userEvent.selectOptions(within(dialog).getByLabelText("Grid"), "2");
    await userEvent.selectOptions(within(dialog).getByLabelText("PBS"), "3");
    fireEvent.change(within(dialog).getByLabelText("Effective from"), { target: { value: "2026-05-01" } });
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Choose a feeder")).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("Reassign", async () => {
    const { reassign } = setupDialogs();
    const dialog = await fillReassign();
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Network change");
    await userEvent.click(within(dialog).getByRole("button", { name: "Reassign" }));
    await vi.waitFor(() => expect(reassign).toHaveBeenCalledTimes(1));
    expect(reassign).toHaveBeenCalledWith({ feeder_id: 7, pbs_id: 3, effective_from: "2026-05-01", effective_to: null, reason: "Network change" });
  });
});

// ---- list search and filters (Administration UX, phase 5) -----------------------------------------------------
describe("AssignmentsPage list search and filters", () => {
  type Q = Record<string, unknown>;
  function setupList(role: Parameters<typeof makeUser>[0] = "SUPER_ADMIN", route = "/") {
    const rows = [
      { id: 101, feeder_id: 7, pbs_id: 3, effective_from: "2026-01-01", effective_to: null },
      { id: 102, feeder_id: 8, pbs_id: 3, effective_from: "2026-01-01", effective_to: null },
    ];
    const list = vi.fn(async (q: Q) => {
      const items = rows.filter((r) => q.grid_id == null || (q.grid_id === "2") === (r.feeder_id === 8));
      return { items, total: items.length, limit: 25, offset: Number(q.offset ?? 0) };
    });
    const api = fakeApi({
      assignments: { list },
      pbs: { list: vi.fn().mockResolvedValue(page([pbs])) },
      feeders: { list: vi.fn().mockResolvedValue(page([feeder, feeder8, feeder9])) },
      grids: { list: vi.fn().mockResolvedValue(page([grid, grid2])) },
    });
    renderWithProviders(<AssignmentsPage />, { user: makeUser(role), api, route });
    return { list };
  }
  const gridFilter = () => screen.getByLabelText("Grid");
  const feederFilter = () => screen.getByLabelText("Feeder");
  const loaded = () => vi.waitFor(() => expect(within(gridFilter()).getAllByRole("option")).toHaveLength(3));

  it("sends the search once the typing settles", async () => {
    const { list } = setupList();
    await loaded();
    await userEvent.type(screen.getByLabelText("Search feeder, grid or PBS"), "dhaka");
    await vi.waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ q: "dhaka", offset: 0 })));
    expect(list.mock.calls.filter(([q]) => q.q).map(([q]) => q.q)).toEqual(["dhaka"]);
  });

  it("Grid narrows the Feeder filter, clears a feeder that does not fit, and is sent as grid_id", async () => {
    const { list } = setupList();
    await loaded();
    expect(within(feederFilter()).getAllByRole("option")).toHaveLength(4);             // All + 3 feeders
    await userEvent.selectOptions(feederFilter(), "9");
    await userEvent.selectOptions(gridFilter(), "1");                                     // F9 is on grid 1: kept
    expect(feederFilter()).toHaveValue("9");
    expect(within(feederFilter()).getAllByRole("option").map((o) => o.textContent)).toEqual(["All", "G1 / F7", "G1 / F9"]);
    await userEvent.selectOptions(gridFilter(), "2");                                     // F9 is not on grid 2: cleared
    expect(feederFilter()).toHaveValue("");
    expect(within(feederFilter()).getAllByRole("option").map((o) => o.textContent)).toEqual(["All", "G2 / F8"]);
    await vi.waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ grid_id: "2", feeder_id: null })));
  });

  it("combines search, Grid, PBS and Effective-on, and Reset filters clears them all", async () => {
    const { list } = setupList();
    await loaded();
    await userEvent.selectOptions(gridFilter(), "1");
    await userEvent.selectOptions(screen.getByLabelText("PBS"), "3");
    fireEvent.change(screen.getByLabelText("Effective on"), { target: { value: "2026-05-01" } });
    await userEvent.type(screen.getByLabelText("Search feeder, grid or PBS"), "f7");
    await vi.waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({
      q: "f7", grid_id: "1", pbs_id: "3", as_of: "2026-05-01", feeder_id: null, offset: 0,
    })));
    await userEvent.click(screen.getByRole("button", { name: "Reset filters" }));
    await vi.waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({
      q: null, grid_id: null, pbs_id: null, as_of: null, feeder_id: null,
    })));
    expect(screen.getByLabelText("Search feeder, grid or PBS")).toHaveValue("");
    expect(gridFilter()).toHaveValue("");
    expect(screen.getByLabelText("Effective on")).toHaveValue("");
    expect(screen.queryByRole("button", { name: "Reset filters" })).not.toBeInTheDocument();
  });

  it("search or a filter change starts at page 1 and never sends the old offset with new criteria", async () => {
    const { list } = setupList("SUPER_ADMIN", "/?offset=25");
    await vi.waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ offset: 25 })));
    await loaded();
    await userEvent.selectOptions(gridFilter(), "2");
    await vi.waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ grid_id: "2", offset: 0 })));
    expect(list.mock.calls.some(([q]) => q.grid_id === "2" && q.offset !== 0)).toBe(false);
  });

  it("read-only users can search and filter, and get no actions", async () => {
    const { list } = setupList("PBS_OPERATOR");
    await loaded();
    expect(screen.queryByRole("button", { name: "Add assignment" })).not.toBeInTheDocument();
    await userEvent.selectOptions(gridFilter(), "2");
    await userEvent.type(screen.getByLabelText("Search feeder, grid or PBS"), "f8");
    await vi.waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ q: "f8", grid_id: "2" })));
  });
});
