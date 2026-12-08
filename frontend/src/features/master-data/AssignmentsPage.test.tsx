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
