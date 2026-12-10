import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { Page, Zone } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ZonesPage } from "./ZonesPage";

const page = (items: Zone[]): Page<Zone> => ({ items, total: items.length, limit: 25, offset: 0 });
const north: Zone = { id: 1, code: "N", name: "North" };

describe("ZonesPage (reference for the CRUD pattern)", () => {
  it("is read-only for users without master_data:manage", async () => {
    const api = fakeApi({ zones: { list: vi.fn().mockResolvedValue(page([north])) } });
    renderWithProviders(<ZonesPage />, { user: makeUser("PBS_OPERATOR"), api });
    expect(await screen.findByText("North")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /add zone/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /edit/i })).not.toBeInTheDocument();
    expect(screen.getByText(/view this list but not change it/i)).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    const api = fakeApi({ zones: { list: vi.fn().mockResolvedValue(page([])) } });
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api });
    expect(await screen.findByText("No zone records yet.")).toBeInTheDocument();
  });

  it("validates, creates and sends the trimmed payload", async () => {
    const create = vi.fn().mockResolvedValue(north);
    const api = fakeApi({ zones: { list: vi.fn().mockResolvedValue(page([])), create } });
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api });
    await userEvent.click(await screen.findByRole("button", { name: /add zone/i }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect((await within(dialog).findAllByText("Required")).length).toBe(2);
    expect(create).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByLabelText("Code"), "  S ");
    await userEvent.type(within(dialog).getByLabelText("Name"), "South");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(create).toHaveBeenCalledWith({ code: "S", name: "South" });
  });

  it("maps a server 409 into the dialog without closing it", async () => {
    const create = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "A zone with this code already exists"));
    const api = fakeApi({ zones: { list: vi.fn().mockResolvedValue(page([])), create } });
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api });
    await userEvent.click(await screen.findByRole("button", { name: /add zone/i }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Code"), "N");
    await userEvent.type(within(dialog).getByLabelText("Name"), "North");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("A zone with this code already exists")).toBeInTheDocument();
    expect(dialog).toHaveAttribute("open");
  });

  it("maps 422 field errors onto the right input", async () => {
    const details = [{ loc: ["body", "name"], msg: "String should have at most 200 characters" }];
    const create = vi.fn().mockRejectedValue(new ApiError(422, "validation_error", "Invalid request", null, details));
    const api = fakeApi({ zones: { list: vi.fn().mockResolvedValue(page([])), create } });
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api });
    await userEvent.click(await screen.findByRole("button", { name: /add zone/i }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Code"), "N");
    await userEvent.type(within(dialog).getByLabelText("Name"), "North");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("String should have at most 200 characters")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Name")).toHaveAttribute("aria-invalid", "true");
  });

  it("asks for confirmation before deleting and explains a refusal", async () => {
    const remove = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "Record is still referenced by other data (or refers to a missing record)"));
    const api = fakeApi({ zones: { list: vi.fn().mockResolvedValue(page([north])), remove } });
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api });
    await userEvent.click(await screen.findByRole("button", { name: "Delete N North" }));
    expect(remove).not.toHaveBeenCalled();
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(remove).toHaveBeenCalledWith(1);
    expect(await screen.findByText(/still referenced/i)).toBeInTheDocument();
  });

  // ---- search (Administration UX, phase 1) ------------------------------------------------------------------------
  const south: Zone = { id: 2, code: "S", name: "South" };
  const searchApi = () => {
    const list = vi.fn((q: { q?: string; offset?: number }) => {
      const t = (q.q ?? "").toLowerCase();
      const items = [north, south].filter((z) => t === "" || z.code.toLowerCase().includes(t) || z.name.toLowerCase().includes(t));
      return Promise.resolve({ items, total: items.length, limit: 25, offset: q.offset ?? 0 });
    });
    return { list, api: fakeApi({ zones: { list } }) };
  };
  const box = () => screen.getByLabelText("Search code or name");

  it("search: sends q to the server once the typing settles, and shows the matches", async () => {
    const { list, api } = searchApi();
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api });
    expect(await screen.findByText("South")).toBeInTheDocument();
    expect(list).toHaveBeenLastCalledWith(expect.not.objectContaining({ q: expect.anything() }));     // no q until typed
    await userEvent.type(box(), "NoR");
    await waitFor(() => expect(screen.queryByText("South")).not.toBeInTheDocument());
    expect(screen.getByText("North")).toBeInTheDocument();
    const withQ = list.mock.calls.filter(([q]) => q.q !== undefined).map(([q]) => q.q);
    expect(withQ).toEqual(["NoR"]);                         // debounced: one request for the whole word, text sent as typed
  });

  it("search: no match shows a message with Clear search, which restores the full list without q", async () => {
    const { list, api } = searchApi();
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api });
    await screen.findByText("North");
    await userEvent.type(box(), "zzz");
    expect(await screen.findByText(/No zone records match/)).toHaveTextContent("No zone records match \u201czzz\u201d.");
    expect(screen.queryByText("No zone records yet.")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(await screen.findByText("North")).toBeInTheDocument();
    expect(box()).toHaveValue("");
    expect(list).toHaveBeenLastCalledWith(expect.not.objectContaining({ q: expect.anything() }));
  });

  it("search: Escape and the Clear button empty the box; Clear is shown only when there is text", async () => {
    const { api } = searchApi();
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api });
    await screen.findByText("North");
    expect(screen.queryByRole("button", { name: "Clear: Search code or name" })).not.toBeInTheDocument();
    await userEvent.type(box(), "south");
    await waitFor(() => expect(screen.queryByText("North")).not.toBeInTheDocument());
    await userEvent.keyboard("{Escape}");
    expect(box()).toHaveValue("");
    expect(await screen.findByText("North")).toBeInTheDocument();
    await userEvent.type(box(), "s");
    await userEvent.click(screen.getByRole("button", { name: "Clear: Search code or name" }));
    expect(box()).toHaveValue("");
  });

  it("search: a new search starts at page 1, never at the old offset", async () => {
    const { list, api } = searchApi();
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api, route: "/?offset=25" });
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ offset: 25 })));
    await userEvent.type(box(), "north");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ q: "north", offset: 0 })));
    expect(list.mock.calls.some(([q]) => q.q === "north" && q.offset !== 0)).toBe(false);
  });

  it("search: read-only users can search too", async () => {
    const { list, api } = searchApi();
    renderWithProviders(<ZonesPage />, { user: makeUser("PBS_OPERATOR"), api });
    await screen.findByText("North");
    await userEvent.type(box(), "s");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ q: "s" })));
    expect(screen.queryByRole("button", { name: /add zone/i })).not.toBeInTheDocument();
  });

  it("search: paging inside a search keeps q and moves the offset", async () => {
    const many = Array.from({ length: 30 }, (_, i): Zone => ({ id: i + 1, code: `Z${String(i).padStart(2, "0")}`, name: `Zone ${i}` }));
    const list = vi.fn((q: { q?: string; offset?: number; limit?: number }) => {
      const t = (q.q ?? "").toLowerCase();
      const all = many.filter((z) => z.name.toLowerCase().includes(t));
      const off = q.offset ?? 0;
      return Promise.resolve({ items: all.slice(off, off + 25), total: all.length, limit: 25, offset: off });
    });
    renderWithProviders(<ZonesPage />, { user: makeUser("SUPER_ADMIN"), api: fakeApi({ zones: { list } }) });
    await screen.findByText("Zone 0");
    await userEvent.type(box(), "zone");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ q: "zone", offset: 0 })));
    await userEvent.click(await screen.findByRole("button", { name: /next/i }));
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ q: "zone", offset: 25 })));
    expect(await screen.findByText("Zone 29")).toBeInTheDocument();
  });
});
