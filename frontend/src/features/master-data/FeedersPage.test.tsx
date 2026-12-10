import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Feeder, Grid } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { FeedersPage } from "./FeedersPage";

const grid = (id: number, code: string, name: string): Grid => ({
  id, code, name, district: null, address_line: null, division: null, upazila: null, elevation_m: null,
  latitude: null, longitude: null, site_boundary: null, is_active: true,
});
const GRIDS = [grid(1, "GA", "Aminbazar"), grid(2, "GB", "Kalurghat")];
const ALL: Feeder[] = [
  { id: 1, grid_id: 1, code: "F-01", name: "Mirpur 1", is_active: true },
  { id: 2, grid_id: 1, code: "F-02", name: "Mirpur 2", is_active: false },
  { id: 3, grid_id: 2, code: "K-01", name: "Port", is_active: true },
];
type Q = { q?: string; offset?: number; grid_id?: string; is_active?: string };

/** A fake server applying q (code/name), grid_id and is_active like the API. */
function setup(role: Parameters<typeof makeUser>[0] = "SUPER_ADMIN", route = "/") {
  const list = vi.fn((q: Q) => {
    const t = (q.q ?? "").toLowerCase();
    const items = ALL.filter((f) => [f.code, f.name].some((v) => v.toLowerCase().includes(t)))
      .filter((f) => q.grid_id === undefined || String(f.grid_id) === q.grid_id)
      .filter((f) => q.is_active === undefined || String(f.is_active) === q.is_active);
    return Promise.resolve({ items, total: items.length, limit: 25, offset: q.offset ?? 0 });
  });
  const create = vi.fn().mockResolvedValue({});
  const grids = vi.fn().mockResolvedValue({ items: GRIDS, total: GRIDS.length, limit: 200, offset: 0 });
  renderWithProviders(<FeedersPage />, { user: makeUser(role), api: fakeApi({ feeders: { list, create }, grids: { list: grids } }), route });
  const gridFilter = () => screen.getByLabelText("Grid");
  return { list, create, box: () => screen.getByLabelText("Search code or name"), gridFilter, status: () => screen.getByLabelText("Status") };
}
const gridsLoaded = () => waitFor(() => expect(screen.getAllByRole("option", { name: "GB – Kalurghat" }).length).toBeGreaterThan(0));

describe("FeedersPage search and filters", () => {
  it("search + Grid + Status combine in one request each, and Reset filters clears everything", async () => {
    const { list, box, gridFilter, status } = setup();
    await screen.findByText("Port");
    await gridsLoaded();
    await userEvent.selectOptions(gridFilter(), "GA – Aminbazar");
    await waitFor(() => expect(screen.queryByText("Port")).not.toBeInTheDocument());
    await userEvent.selectOptions(status(), "Inactive");
    await waitFor(() => expect(screen.queryByText("Mirpur 1")).not.toBeInTheDocument());
    await userEvent.type(box(), "mirpur");
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ q: "mirpur", grid_id: "1", is_active: "false" })));
    expect(screen.getByText("Mirpur 2")).toBeInTheDocument();
    expect(list.mock.calls.filter(([q]) => q.q !== undefined).map(([q]) => q.q)).toEqual(["mirpur"]);   // typing debounced

    await userEvent.click(screen.getByRole("button", { name: "Reset filters" }));
    expect(await screen.findByText("Port")).toBeInTheDocument();
    const last = list.mock.calls.at(-1)![0];
    expect(last).not.toHaveProperty("q");
    expect(last).not.toHaveProperty("grid_id");
    expect(last).not.toHaveProperty("is_active");
  });

  it("no match with filters shows the message with Reset filters", async () => {
    const { box, gridFilter } = setup();
    await screen.findByText("Port");
    await gridsLoaded();
    await userEvent.selectOptions(gridFilter(), "GB – Kalurghat");
    await userEvent.type(box(), "mirpur");
    expect(await screen.findByText("No feeder records match the current search and filters.")).toBeInTheDocument();
  });

  it("a filter change starts at page 1", async () => {
    const { list, status } = setup("SUPER_ADMIN", "/?offset=25");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ offset: 25 })));
    await userEvent.selectOptions(status(), "Active");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ is_active: "true", offset: 0 })));
    expect(list.mock.calls.some(([q]) => q.is_active === "true" && q.offset !== 0)).toBe(false);
  });

  it("read-only users can search and filter, and get no actions", async () => {
    const { list, box, status } = setup("PBS_OPERATOR");
    await screen.findByText("Port");
    expect(screen.queryByRole("button", { name: /add feeder/i })).not.toBeInTheDocument();
    await userEvent.selectOptions(status(), "Active");
    await userEvent.type(box(), "k-");
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ q: "k-", is_active: "true" })));
    expect(await screen.findByText("Port")).toBeInTheDocument();
  });

  it("the New feeder form still requires a grid and sends it; Edit still shows the grid read-only", async () => {
    const { create } = setup();
    await screen.findByText("Port");
    await gridsLoaded();
    await userEvent.click(screen.getByRole("button", { name: /add feeder/i }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Code"), "F-09");
    await userEvent.type(within(dialog).getByLabelText("Name"), "New");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Choose a grid")).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
    await userEvent.selectOptions(within(dialog).getByLabelText("Grid"), "2");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith({ grid_id: 2, code: "F-09", name: "New" }));
  });

  it("Edit feeder still shows the grid as not changeable", async () => {
    setup();
    await gridsLoaded();
    await userEvent.click(await screen.findByRole("button", { name: "Edit K-01 Port" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("(cannot be changed)")).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Grid")).not.toBeInTheDocument();
  });
});
