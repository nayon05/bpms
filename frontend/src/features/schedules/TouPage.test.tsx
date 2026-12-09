import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Page, Pbs, TouAssignment, TouHoliday, TouSchedule, TouVersion } from "../../api/types";
import { PERM } from "../../lib/permissions";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { TouPage } from "./TouPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const pbs = { id: 7, code: "PA", name: "PBS A", zone_id: 1, is_active: true } as Pbs;
const ver = (id: number, version_no: number, status: string, bands: TouVersion["bands"] = []): TouVersion => ({
  id, tou_schedule_id: 1, version_no, timezone: "Asia/Dhaka", status, description: null, activated_by: null,
  activated_at: status === "DRAFT" ? null : "2026-12-01T00:00:00Z", created_at: "2026-11-30T00:00:00Z", bands,
});
const schedule: TouSchedule = { id: 1, schedule_key: "TARIFF", description: null, created_at: "2026-11-30T00:00:00Z", versions: [ver(11, 1, "ACTIVE"), ver(12, 2, "DRAFT")] };
const draftBands = [
  { id: 1, day_type: "NORMAL", category: "OFF_PEAK", start_minute: 0, duration_minutes: 1020 },
  { id: 2, day_type: "NORMAL", category: "PEAK", start_minute: 1020, duration_minutes: 300 },
];
const holiday: TouHoliday = { id: 3, holiday_date: "2026-12-16", name: "Victory Day", added_by: 1, added_at: "2026-11-01T00:00:00Z", add_reason: null, revoked_by: null, revoked_at: null, revoke_reason: null };
const assignment: TouAssignment = { id: 9, pbs_id: 7, tou_schedule_version_id: 11, effective_from: "2027-01-01", effective_to: null, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z" };

function setup(user = makeUser("SUPER_ADMIN"), overrides: Record<string, unknown> = {}) {
  const tou = {
    list: vi.fn().mockResolvedValue(page([schedule])),
    version: vi.fn().mockResolvedValue(ver(12, 2, "DRAFT", draftBands)),
    replaceBands: vi.fn().mockResolvedValue(ver(12, 2, "DRAFT")),
    validate: vi.fn().mockResolvedValue({ valid: true, problems: [] }),
    activate: vi.fn().mockResolvedValue(ver(12, 2, "ACTIVE")),
    retire: vi.fn(),
    create: vi.fn(),
    createVersion: vi.fn(),
    holidays: {
      list: vi.fn().mockResolvedValue(page([holiday])), revisions: vi.fn().mockResolvedValue(page([])),
      add: vi.fn().mockResolvedValue(holiday), revoke: vi.fn().mockResolvedValue(holiday),
    },
    assignments: {
      list: vi.fn().mockResolvedValue(page([assignment])), history: vi.fn().mockResolvedValue(page([])),
      create: vi.fn().mockResolvedValue(assignment), change: vi.fn(), assignMissing: vi.fn(), remove: vi.fn().mockResolvedValue(undefined),
    },
    ...overrides,
  };
  const api = fakeApi({ pbs: { list: vi.fn().mockResolvedValue(page([pbs])) }, schedules: { tou } });
  renderWithProviders(<TouPage />, { user, api });
  return tou;
}

describe("TouPage", () => {
  it("offers edit and activation for drafts, retirement for active versions", async () => {
    setup();
    const table = await screen.findByRole("table", { name: "TOU schedule versions" });
    expect(within(table).getByText("TARIFF v1")).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Edit bands of TARIFF v2" })).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Activate TARIFF v2" })).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Retire TARIFF v1" })).toBeInTheDocument();
    expect(within(table).queryByRole("button", { name: "Activate TARIFF v1" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New TOU schedule" })).toBeInTheDocument();
  });

  it("is read-only for a reader without schedules:manage", async () => {
    const reader = { ...makeUser("SUPER_ADMIN"), permissions: [PERM.SCHEDULES_READ] };
    setup(reader);
    const table = await screen.findByRole("table", { name: "TOU schedule versions" });
    expect(within(table).getByRole("button", { name: "View bands of TARIFF v2" })).toBeInTheDocument();
    expect(within(table).queryByRole("button", { name: /Activate|Retire|Edit bands/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New TOU schedule" })).not.toBeInTheDocument();
  });

  it("previews a coverage gap, then saves the completed bands in order", async () => {
    const tou = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Edit bands of TARIFF v2" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/Not covered on normal days \(weekends included\): 22:00–24:00/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Add band" }));
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Band 3 to" }), "24:00");
    expect(await within(dialog).findByText(/Each day type covers the 24 hours exactly once/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save bands" }));
    await waitFor(() => expect(tou.replaceBands).toHaveBeenCalledWith(12, [
      { day_type: "NORMAL", category: "OFF_PEAK", start_minute: 0, duration_minutes: 1020 },
      { day_type: "NORMAL", category: "PEAK", start_minute: 1020, duration_minutes: 300 },
      { day_type: "NORMAL", category: "OFF_PEAK", start_minute: 1320, duration_minutes: 120 },
    ]));
  });

  it("does not save a band with an invalid time", async () => {
    const tou = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Edit bands of TARIFF v2" }));
    const dialog = await screen.findByRole("dialog");
    const to = await within(dialog).findByRole("textbox", { name: "Band 1 to" });
    await userEvent.clear(to);
    await userEvent.type(to, "25:00");
    expect(within(dialog).getByText(/Enter the end as HH:MM/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save bands" }));
    expect(tou.replaceBands).not.toHaveBeenCalled();
  });

  it("asks the server first and refuses activation while the bands do not cover the day", async () => {
    const tou = setup(makeUser("SUPER_ADMIN"), { validate: vi.fn().mockResolvedValue({ valid: false, problems: [{ kind: "GAP", day_type: "NORMAL", from_minute: 1320, to_minute: 1440 }] }) });
    await userEvent.click(await screen.findByRole("button", { name: "Activate TARIFF v2" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/Not covered on normal days/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Activate" })).toBeDisabled();
    expect(tou.activate).not.toHaveBeenCalled();
  });

  it("activates after the server check passes", async () => {
    const tou = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Activate TARIFF v2" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("Server check passed");
    await userEvent.click(within(dialog).getByRole("button", { name: "Activate" }));
    await waitFor(() => expect(tou.activate).toHaveBeenCalledWith(12));
  });

  it("requires a reason for a holiday dated today or earlier", async () => {
    const tou = setup();
    await userEvent.click(screen.getByRole("tab", { name: "Holiday calendar" }));
    expect(await screen.findByRole("table", { name: "National holidays" })).toHaveTextContent("Victory Day");
    await userEvent.click(screen.getByRole("button", { name: "Add holiday" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Date"), "2020-03-26");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Independence Day");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText(/give a reason \(the change is retroactive\)/)).toBeInTheDocument();
    expect(tou.holidays.add).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByLabelText(/Reason/), "Missing from the initial load");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(tou.holidays.add).toHaveBeenCalledWith({ holiday_date: "2020-03-26", name: "Independence Day", reason: "Missing from the initial load" }));
  });

  it("cancels a TOU assignment only with a reason", async () => {
    const tou = setup();
    await userEvent.click(screen.getByRole("tab", { name: "PBS assignments" }));
    const table = await screen.findByRole("table", { name: "PBS TOU schedule assignments" });
    expect(within(table).getByText("TARIFF v1")).toBeInTheDocument();
    await userEvent.click(within(table).getByRole("button", { name: /Cancel the assignment of PA/ }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Cancel assignment" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Wrong start date");
    await userEvent.click(confirm);
    await waitFor(() => expect(tou.assignments.remove).toHaveBeenCalledWith(9, "Wrong start date"));
  });

  it("offers only active versions for a new assignment", async () => {
    setup();
    await userEvent.click(screen.getByRole("tab", { name: "PBS assignments" }));
    await screen.findByRole("table", { name: "PBS TOU schedule assignments" });
    await userEvent.click(screen.getByRole("button", { name: "Add assignment" }));
    const dialog = await screen.findByRole("dialog");
    const select = within(dialog).getByLabelText("TOU schedule version (active)");
    const options = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Select…", "TARIFF v1"]);
  });
});
