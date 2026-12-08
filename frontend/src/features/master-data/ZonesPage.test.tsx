import { screen, within } from "@testing-library/react";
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
});
