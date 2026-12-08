import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { QualityExplorer } from "./QualityExplorer";

const empty = { items: [], total: 0, limit: 200, offset: 0 };

describe("QualityExplorer", () => {
  it("says so, and offers a retry, when the list of target definitions cannot be loaded (the selectors would otherwise be silently empty)", async () => {
    const list = vi.fn().mockRejectedValue(new ApiError(500, "internal_error", "Database unavailable"));
    const api = fakeApi({ pbs: { list: vi.fn().mockResolvedValue(empty) }, forecasting: { targets: { list } } });
    renderWithProviders(<QualityExplorer />, { user: makeUser("SUPER_ADMIN"), api });
    expect(await screen.findByText("Target definitions could not be loaded")).toBeInTheDocument();
    const calls = list.mock.calls.length;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(list.mock.calls.length).toBeGreaterThan(calls);
  });

  it("shows no error notice when the definitions load", async () => {
    const list = vi.fn().mockResolvedValue({ ...empty, items: [{ id: 1, name: "Reported demand", version: 1, status: "APPROVED" }], total: 1 });
    const api = fakeApi({ pbs: { list: vi.fn().mockResolvedValue(empty) }, forecasting: { targets: { list } } });
    renderWithProviders(<QualityExplorer />, { user: makeUser("SUPER_ADMIN"), api });
    expect(await screen.findAllByRole("option", { name: /Reported demand v1/ })).toHaveLength(2);      // both selectors list it
    expect(screen.queryByText("Target definitions could not be loaded")).not.toBeInTheDocument();
  });
});
