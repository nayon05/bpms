import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Grid } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { GridsPage } from "./GridsPage";

const grid = (id: number, code: string, name: string, district: string | null): Grid => ({
  id, code, name, district, address_line: null, division: null, upazila: null, elevation_m: null,
  latitude: null, longitude: null, site_boundary: null, is_active: true,
});
const GRIDS = [grid(1, "AGR-132", "Aminbazar", "Dhaka"), grid(2, "KLR-132", "Kalurghat", "Chattogram"), grid(3, "NEW-1", "New site", null)];

/** A fake server that searches code, name and district like the API does (case-insensitive substring). */
function setup(role: Parameters<typeof makeUser>[0] = "SUPER_ADMIN") {
  const list = vi.fn((q: { q?: string; offset?: number }) => {
    const t = (q.q ?? "").toLowerCase();
    const items = GRIDS.filter((g) => [g.code, g.name, g.district ?? ""].some((v) => v.toLowerCase().includes(t)));
    return Promise.resolve({ items, total: items.length, limit: 25, offset: q.offset ?? 0 });
  });
  renderWithProviders(<GridsPage />, { user: makeUser(role), api: fakeApi({ grids: { list } }) });
  return { list, box: () => screen.getByLabelText("Search code, name or district") };
}

describe("GridsPage search", () => {
  it("sends q once the typing settles and shows only the matches (district included)", async () => {
    const { list, box } = setup();
    expect(await screen.findByText("Aminbazar")).toBeInTheDocument();
    expect(list).toHaveBeenLastCalledWith(expect.not.objectContaining({ q: expect.anything() }));
    await userEvent.type(box(), "chatto");
    await waitFor(() => expect(screen.queryByText("Aminbazar")).not.toBeInTheDocument());
    expect(screen.getByText("Kalurghat")).toBeInTheDocument();
    expect(list.mock.calls.filter(([q]) => q.q !== undefined).map(([q]) => q.q)).toEqual(["chatto"]);
  });

  it("no match shows the message and Clear search restores the list", async () => {
    const { box } = setup();
    await screen.findByText("Aminbazar");
    await userEvent.type(box(), "sylhet");
    expect(await screen.findByText(/No grid records match/)).toHaveTextContent("No grid records match “sylhet”.");
    await userEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(await screen.findByText("Aminbazar")).toBeInTheDocument();
    expect(box()).toHaveValue("");
  });

  it("a new search starts at page 1", async () => {
    const list = vi.fn((q: { q?: string; offset?: number }) => Promise.resolve({ items: GRIDS, total: GRIDS.length, limit: 25, offset: q.offset ?? 0 }));
    renderWithProviders(<GridsPage />, { user: makeUser("SUPER_ADMIN"), api: fakeApi({ grids: { list } }), route: "/?offset=25" });
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ offset: 25 })));
    await userEvent.type(screen.getByLabelText("Search code, name or district"), "dhaka");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ q: "dhaka", offset: 0 })));
    expect(list.mock.calls.some(([q]) => q.q === "dhaka" && q.offset !== 0)).toBe(false);
  });

  it("keeps the existing actions: managers still see Add, Edit and Delete", async () => {
    setup();
    expect(await screen.findByRole("button", { name: "Edit AGR-132 Aminbazar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete AGR-132 Aminbazar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /add grid/i })).toBeInTheDocument();
  });

  it("read-only users can search but get no actions", async () => {
    const { list, box } = setup("PBS_OPERATOR");
    await screen.findByText("Aminbazar");
    expect(screen.queryByRole("button", { name: /add grid/i })).not.toBeInTheDocument();
    await userEvent.type(box(), "new");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ q: "new" })));
    expect(await screen.findByText("New site")).toBeInTheDocument();
  });
});
