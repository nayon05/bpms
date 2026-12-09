import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { CurrentUser } from "../../lib/permissions";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { HolidayCoverageCard } from "./HolidayCoverageCard";

const v1 = { id: 1, version_no: 1, covered_from: "2025-01-01", covered_to: "2026-12-31", effective_from: "2026-12-09T04:00:00Z",
  reason: "gazette 2025-2026", created_by: 1, current: true };

function setup(current: typeof v1 | null, user: CurrentUser = makeUser("SUPER_ADMIN", null), change = vi.fn().mockResolvedValue(v1)) {
  const overview = vi.fn().mockResolvedValue({ current, versions: current ? [current] : [], calendar_revision: 4, holidays_in_coverage: 22 });
  renderWithProviders(<HolidayCoverageCard />, { user, api: fakeApi({ holidayCoverage: { overview, change } }) });
  return { change };
}

describe("HolidayCoverageCard", () => {
  it("shows the declared range, the calendar revision and the history", async () => {
    setup(v1);
    expect((await screen.findAllByText("2025-01-01 to 2026-12-31")).length).toBe(2);
    expect(screen.getByText("22")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Holiday coverage history" })).toBeInTheDocument();
    expect(screen.queryByText(/new training runs will fail/)).toBeNull();
  });

  it("warns that training fails while nothing is declared", async () => {
    setup(null);
    expect(await screen.findByText(/new training runs will fail/)).toBeInTheDocument();
    expect(screen.getByText("No coverage has ever been declared.")).toBeInTheDocument();
  });

  it("sends a new range with a reason and refuses an incomplete form", async () => {
    const { change } = setup(v1);
    await screen.findByText("22");
    await userEvent.click(screen.getByRole("button", { name: "Save new coverage version" }));
    expect(await screen.findByText(/first covered date/)).toBeInTheDocument();
    expect(change).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("First covered date"), { target: { value: "2025-01-01" } });
    fireEvent.change(screen.getByLabelText("Last covered date (inclusive)"), { target: { value: "2027-12-31" } });
    await userEvent.type(screen.getByLabelText("Reason"), "2027 gazette entered");
    await userEvent.click(screen.getByRole("button", { name: "Save new coverage version" }));
    await waitFor(() => expect(change).toHaveBeenCalledWith({ covered_from: "2025-01-01", covered_to: "2027-12-31", reason: "2027 gazette entered" }));
  });

  it("can withdraw the declaration, and shows the server's refusal", async () => {
    const { change } = setup(v1, undefined, vi.fn().mockRejectedValue(new ApiError(409, "nothing_to_change", "This is already the declared coverage")));
    await screen.findByText("22");
    await userEvent.click(screen.getByRole("checkbox", { name: /Withdraw the declaration/ }));
    expect(screen.queryByLabelText("First covered date")).toBeNull();
    await userEvent.type(screen.getByLabelText("Reason"), "gazette under review");
    await userEvent.click(screen.getByRole("button", { name: "Save new coverage version" }));
    await waitFor(() => expect(change).toHaveBeenCalledWith({ covered_from: null, covered_to: null, reason: "gazette under review" }));
    expect(await screen.findByText("This is already the declared coverage")).toBeInTheDocument();
  });

  it("is read-only for someone who may read schedules but not manage them", async () => {
    setup(v1, { ...makeUser("PBS_ADMIN"), permissions: ["schedules:read"] });
    await screen.findByText("22");
    expect(screen.queryByRole("button", { name: "Save new coverage version" })).toBeNull();
  });

  it("shows an error when the coverage cannot be loaded", async () => {
    renderWithProviders(<HolidayCoverageCard />, { user: makeUser("SUPER_ADMIN", null),
      api: fakeApi({ holidayCoverage: { overview: vi.fn().mockRejectedValue(new ApiError(500, "internal_error", "boom")), change: vi.fn() } }) });
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
