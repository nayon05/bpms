import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { OperationalSchedule, Page, Pbs, PbsScheduleAssignment } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { SchedulesPage } from "./SchedulesPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const pbs = { id: 7, code: "PA", name: "PBS A", zone_id: 1, is_active: true } as Pbs;
const schedule: OperationalSchedule = {
  id: 1, schedule_key: "STANDARD-60-BEGINNING", description: null, created_at: "2026-01-01T00:00:00Z",
  versions: [{ id: 11, schedule_id: 1, version_no: 1, timezone: "Asia/Dhaka", day_start: "00:00", day_start_minute: 0, period_minutes: 60,
    period_convention: "BEGINNING", grace_minutes: 15, late_entry_policy: "ALLOW_REASON", description: null, created_at: "2026-01-01T00:00:00Z" }],
};
const assignment: PbsScheduleAssignment = {
  id: 5, pbs_id: 7, schedule_version_id: 11, effective_from: "2026-12-10", effective_to: null, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z",
};

function setup(remove = vi.fn().mockResolvedValue(undefined), createVersion = vi.fn().mockResolvedValue({})) {
  const api = fakeApi({
    pbs: { list: vi.fn().mockResolvedValue(page([pbs])) },
    schedules: { list: vi.fn().mockResolvedValue(page([schedule])), createVersion, coverage: vi.fn().mockImplementation(({ kind }: { kind: string }) => Promise.resolve({ kind, as_of: "2026-12-04", pbs_total: 2, covered_total: 2, unscheduled_total: 0, limit: 50, offset: 0, items: [] })), grace: { get: vi.fn().mockResolvedValue({ server_time: "2026-12-04T10:00:00+06:00", minimum: 5, maximum: 60, default: 15,
      current: { id: 1, version_no: 1, grace_minutes: 15, effective_from: "2000-01-01T00:00:00Z", reason: "Approved baseline", created_by: null, created_at: "2026-01-01T00:00:00Z", state: "CURRENT", cancellable: false }, versions: [] }) }, assignments: { list: vi.fn().mockResolvedValue(page([assignment])), remove } },
  });
  renderWithProviders(<SchedulesPage />, { user: makeUser("SUPER_ADMIN"), api });
  return { remove, createVersion };
}

describe("SchedulesPage", () => {
  it("lists schedule versions and PBS assignments with readable labels and no invented values", async () => {
    setup();
    const versions = await screen.findByRole("table", { name: "Operational schedule versions" });
    expect(within(versions).getByText("STANDARD-60-BEGINNING v1")).toBeInTheDocument();
    expect(within(versions).getByText("Allowed with a reason")).toBeInTheDocument();
    const rows = await screen.findByRole("table", { name: "PBS operational schedule assignments" });
    expect(within(rows).getByText("PA")).toBeInTheDocument();
    expect(within(rows).getByText("STANDARD-60-BEGINNING v1")).toBeInTheDocument();
    expect(within(rows).getByText("Open-ended")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add assignment" })).toBeInTheDocument();
  });

  it("creates a 06:00 / 30-minute / end-labelled version with the fixed values from the contract and describes it first", async () => {
    const createVersion = vi.fn().mockResolvedValue({});
    setup(undefined, createVersion);
    await screen.findByRole("table", { name: "Operational schedule versions" });
    await userEvent.click(screen.getByRole("button", { name: "New schedule version" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText("Schedule"), "1");
    await userEvent.selectOptions(within(dialog).getByLabelText("Period length"), "30");
    await userEvent.selectOptions(within(dialog).getByLabelText("Operational day starts at"), "06:00");
    await userEvent.selectOptions(within(dialog).getByLabelText("Periods are labelled by"), "ENDING");
    expect(within(dialog).getByText(/^48 periods of 30 minutes a day\. The first is 06:00–06:30 \(labelled 06:30\)/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("option", { name: "06:15" })).toBeNull();                     // off the 30-minute grid
    await userEvent.click(within(dialog).getByRole("button", { name: /save/i }));
    await waitFor(() => expect(createVersion).toHaveBeenCalledWith(1, {
      timezone: "Asia/Dhaka", day_start: "06:00", period_minutes: 30, period_convention: "ENDING", grace_minutes: 15,
      late_entry_policy: "ALLOW_REASON", description: null,
    }));
  });

  it("deletes an assignment only after confirmation", async () => {
    const { remove } = setup();
    const rows = await screen.findByRole("table", { name: "PBS operational schedule assignments" });
    await userEvent.click(within(rows).getByRole("button", { name: "Delete" }));
    expect(remove).not.toHaveBeenCalled();
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith(5));
  });
});
