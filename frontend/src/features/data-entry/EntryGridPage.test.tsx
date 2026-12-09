import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { Assignment, EffectiveSchedule, Entry, Feeder, Grid, Page, Pbs, PeriodStateName } from "../../api/types";
import { addDays, todayInTz } from "../../lib/dates";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { EntryGridPage } from "./EntryGridPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 200, offset: 0 });
const pbs = { id: 7, code: "PA", name: "PBS A", zone_id: 1, is_active: true } as Pbs;
const feeder: Feeder = { id: 1, grid_id: 1, code: "F1", name: "Feeder 1", is_active: true };
const grid = { id: 1, code: "G1", name: "Grid 1" } as Grid;
const assignment: Assignment = { id: 1, feeder_id: 1, pbs_id: 7, effective_from: "2025-01-01", effective_to: null };
const entry = (hour: number, status: string, value: string): Entry => ({
  id: hour + 10, assignment_id: 1, feeder_id: 1, pbs_id: 7, entry_date: "2026-01-10", entry_hour: hour,
  received_from_grid_mw: value, local_generation_mw: null, loadshed_mw: null, demand_mw: null, loss_mw: null, status, version: 2,
  entered_by: 1, updated_by: 1, submitted_by: null, submitted_at: null, approved_by: null, approved_at: null, created_at: "", updated_at: "",
});

/** The server's answer for the schedule in force: every hour in `states` (default: all on time) with the standard profile. */
const effectiveBody = (state: (hour: number) => PeriodStateName = () => "ENDED_ON_TIME_WINDOW"): EffectiveSchedule => ({
  pbs_id: 7, on: "2026-01-10", server_time: "2026-01-10T12:00:00+06:00", operational_date: "2026-01-10",
  schedule: { id: 1, schedule_id: 1, schedule_key: "STANDARD-60-BEGINNING", version_no: 1, timezone: "Asia/Dhaka", day_start: "00:00",
    period_minutes: 60, period_convention: "BEGINNING", grace_minutes: 15, late_entry_policy: "ALLOW_REASON" },
  periods: Array.from({ length: 24 }, (_, h) => ({
    period_number: h + 1, label: `${String(h).padStart(2, "0")}:00`, start_at: "2026-01-10T00:00:00+06:00",
    end_at: new Date(Date.UTC(2026, 0, 10, h + 1 - 6, 0)).toISOString(), deadline_at: "2026-01-10T23:59:00+06:00", state: state(h),
  })),
});

function setup(
  bulk = vi.fn().mockResolvedValue({ results: [], created: 0, updated: 0, unchanged: 0, rejected: 0 }),
  meta?: ReturnType<typeof vi.fn>,
  effective: ReturnType<typeof vi.fn> = vi.fn().mockResolvedValue(effectiveBody()),
) {
  const api = fakeApi({
    pbs: { list: vi.fn().mockResolvedValue(page([pbs])) },
    assignments: { list: vi.fn().mockResolvedValue(page([assignment])) },
    feeders: { list: vi.fn().mockResolvedValue(page([feeder])) },
    grids: { list: vi.fn().mockResolvedValue(page([grid])) },
    entries: { list: vi.fn().mockResolvedValue(page([entry(0, "DRAFT", "5.000"), entry(1, "APPROVED", "6.000")])), bulk, transition: vi.fn() },
    operationalTime: { effective },
    ...(meta ? { meta } : {}),
  });
  renderWithProviders(<EntryGridPage />, { user: makeUser("PBS_OPERATOR"), api, dataRouter: true });
  return { api, bulk };
}

const cell = (hour: number) => screen.findByLabelText(new RegExp(`G1 / F1, ${String(hour).padStart(2, "0")}:00`));
const setDate = (value: string) => fireEvent.change(screen.getByLabelText("Date"), { target: { value } });

describe("EntryGridPage", () => {
  it("shows drafts as editable and anything past draft as read-only", async () => {
    setup();
    setDate("2026-01-10");
    expect(await cell(0)).not.toHaveAttribute("aria-readonly", "true");
    expect(await cell(1)).toHaveAttribute("aria-readonly", "true");
    expect(await cell(1)).toHaveValue("6.000");
    expect(await cell(5)).toHaveValue("");                              // no entry yet: editable and empty, not zero
  });

  it("sends only the changed cells and fields when saving", async () => {
    const { bulk } = setup();
    setDate("2026-01-10");
    const c = await cell(2);
    await userEvent.type(c, "7.5");
    const save = screen.getByRole("button", { name: /save drafts \(1\)/i });
    await userEvent.click(save);
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
    expect(bulk).toHaveBeenCalledWith([{ feeder_id: 1, entry_date: "2026-01-10", entry_hour: 2, received_from_grid_mw: "7.5" }], undefined);
  });

  it("blocks saving and points at invalid values", async () => {
    const { bulk } = setup();
    setDate("2026-01-10");
    await userEvent.type(await cell(3), "-5");
    expect(await screen.findByText("Some values are not valid")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /save drafts/i })).toBeDisabled();
    expect(bulk).not.toHaveBeenCalled();
  });

  it("freezes the grid for a future date", async () => {
    setup();
    setDate(addDays(todayInTz(), 3));
    expect(await screen.findByText("Future date")).toBeInTheDocument();
    expect(await cell(0)).toHaveAttribute("aria-readonly", "true");
  });

  it("keeps rejected values in the grid and explains why", async () => {
    const bulk = vi.fn().mockResolvedValue({
      results: [{ index: 0, outcome: "rejected", entry_id: null, error: { code: "conflict", message: "Only DRAFT entries can be edited (this one is SUBMITTED); use a workflow action" } }],
      created: 0, updated: 0, unchanged: 0, rejected: 1,
    });
    setup(bulk);
    setDate("2026-01-10");
    const c = await cell(4);
    await userEvent.type(c, "9");
    await userEvent.click(screen.getByRole("button", { name: /save drafts/i }));
    expect(await screen.findByText(/Only DRAFT entries can be edited/)).toBeInTheDocument();
    expect(await cell(4)).toHaveValue("9");                              // the operator's value is not lost
  });

  it("asks for a reason when a value is for an hour whose entry window has closed, and sends it with the save", async () => {
    const { bulk } = setup(undefined, undefined, vi.fn().mockResolvedValue(effectiveBody(() => "ENDED_LATE")));
    setDate("2026-01-10");
    await userEvent.type(await cell(2), "7.5");
    expect(await screen.findByLabelText("Reason for late entry")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /save drafts \(1\)/i })).toBeDisabled();           // no reason yet
    await userEvent.type(screen.getByLabelText("Reason for late entry"), "  meter link was down ");
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(1\)/i }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
    expect(bulk.mock.calls[0]?.[1]).toBe("  meter link was down ");                              // the API layer trims; the page sends what was typed
  });

  it("keeps Save disabled while the late reason is shorter than 10 characters, and says so", async () => {
    setup(undefined, undefined, vi.fn().mockResolvedValue(effectiveBody(() => "ENDED_LATE")));
    setDate("2026-01-10");
    await userEvent.type(await cell(2), "7.5");
    await userEvent.type(await screen.findByLabelText("Reason for late entry"), "link down");
    expect(await screen.findByText(/reason is too short/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /save drafts \(1\)/i })).toBeDisabled();
  });

  it("does not ask for a reason for hours that are still on time", async () => {
    setup(undefined, undefined, vi.fn().mockResolvedValue(effectiveBody((h) => (h === 2 ? "ENDED_ON_TIME_WINDOW" : "ENDED_LATE"))));
    setDate("2026-01-10");
    await userEvent.type(await cell(2), "7.5");
    expect(screen.queryByLabelText("Reason for late entry")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /save drafts \(1\)/i })).toBeEnabled();
  });

  it("keeps an hour that has not ended read-only and says when it opens", async () => {
    setup(undefined, undefined, vi.fn().mockResolvedValue(effectiveBody((h) => (h >= 5 ? "NOT_ENDED" : "ENDED_ON_TIME_WINDOW"))));
    setDate("2026-01-10");
    const closed = await cell(6);
    expect(closed).toHaveAttribute("aria-readonly", "true");
    expect(closed.getAttribute("title")).toMatch(/^Opens at 07:00/);                                 // the 06:00 hour ends at 07:00 Asia/Dhaka
    expect(await cell(2)).not.toHaveAttribute("aria-readonly", "true");
  });

  it("freezes the grid and explains when no operational schedule applies", async () => {
    setup(undefined, undefined, vi.fn().mockRejectedValue(new ApiError(404, "operational_schedule_missing", "No operational schedule applies")));
    setDate("2026-01-10");
    expect(await screen.findByText("No operational schedule")).toBeInTheDocument();
    expect(await cell(0)).toHaveAttribute("aria-readonly", "true");
  });

  it("freezes the grid for a schedule it cannot draw", async () => {
    const odd = effectiveBody();
    odd.schedule = { ...odd.schedule, period_minutes: 30 };
    setup(undefined, undefined, vi.fn().mockResolvedValue(odd));
    setDate("2026-01-10");
    expect(await screen.findByText("Schedule not supported here yet")).toBeInTheDocument();
    expect(await cell(0)).toHaveAttribute("aria-readonly", "true");
  });

  it("draws a 30-minute grid from 06:00 with the server's labels and names saved periods by their start (Task 10)", async () => {
    const start = (i: number) => new Date(Date.UTC(2026, 0, 10, 0, 30 * i)).toISOString();          // 06:00 Dhaka = 00:00Z
    const half: EffectiveSchedule = {
      ...effectiveBody(),
      schedule: { ...effectiveBody().schedule, schedule_key: "HALF", day_start: "06:00", period_minutes: 30 },
      periods: Array.from({ length: 48 }, (_, i) => ({
        period_number: i + 1, label: `${String((6 + Math.floor(i / 2)) % 24).padStart(2, "0")}:${i % 2 ? "30" : "00"}`,
        start_at: start(i), end_at: start(i + 1), deadline_at: start(i + 1), state: "ENDED_ON_TIME_WINDOW" as const,
      })),
    };
    const { bulk } = setup(undefined, undefined, vi.fn().mockResolvedValue(half));
    setDate("2026-01-10");
    // the fixture entries carry no period_number, so they sit at columns 0 and 1 (06:00 and 06:30)
    expect(await screen.findByLabelText(/G1 \/ F1, 06:30/)).toHaveValue("6.000");
    const c = await screen.findByLabelText(/G1 \/ F1, 02:30/);                                     // period 42, next calendar day
    await userEvent.type(c, "4");
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(1\)/i }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
    expect(bulk).toHaveBeenCalledWith([{ feeder_id: 1, entry_date: "2026-01-10", period_start_at: start(41), received_from_grid_mw: "4" }],
      undefined);
    expect(screen.getByText(/48 periods of 30 minutes from 06:00/)).toBeInTheDocument();
  });

  it("discarding edits restores the server values", async () => {
    setup();
    setDate("2026-01-10");
    const c = await cell(0);
    await userEvent.clear(c);
    await userEvent.type(c, "99");
    await userEvent.click(screen.getByRole("button", { name: "Discard edits" }));
    expect(await cell(0)).toHaveValue("5.000");
  });
});

const metaBody = (over: Record<string, unknown> = {}) => ({
  business_timezone: "Asia/Dhaka", allow_demand_entry: true, bulk_entry_max_items: 200,
  target_approval_require_distinct_user: false, report_default_statuses: ["APPROVED"], ...over,
});

describe("EntryGridPage and the server's policy (/meta)", () => {
  it("saves in batches no larger than the server's limit", async () => {
    const bulk = vi.fn().mockResolvedValue({ results: [], created: 0, updated: 0, unchanged: 0, rejected: 0 });
    setup(bulk, vi.fn().mockResolvedValue(metaBody({ bulk_entry_max_items: 1 })));
    setDate("2026-01-10");
    await userEvent.type(await cell(2), "7.5");
    await userEvent.type(await cell(3), "8.5");
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(2\)/i }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(2));
    expect(bulk.mock.calls.map((c) => (c[0] as unknown[]).length)).toEqual([1, 1]);
  });

  it("removes the demand measure and says why when the server forbids demand entry", async () => {
    setup(undefined, vi.fn().mockResolvedValue(metaBody({ allow_demand_entry: false })));
    expect(await screen.findByText(/Entering demand is switched off on this server/)).toBeInTheDocument();
    const options = within(screen.getByLabelText("Measure to edit")).getAllByRole("option");
    expect(options).toHaveLength(4);
    expect(options.some((o) => /system loss/i.test(o.textContent ?? ""))).toBe(true);
    expect(options.some((o) => /demand/i.test(o.textContent ?? ""))).toBe(false);
  });

  it("keeps offering demand when the server allows it", async () => {
    setup(undefined, vi.fn().mockResolvedValue(metaBody()));
    await cell(2);
    await waitFor(() => expect(within(screen.getByLabelText("Measure to edit")).getAllByRole("option")).toHaveLength(5));
    expect(screen.queryByText(/switched off on this server/)).not.toBeInTheDocument();
  });

  it("falls back to offering demand (the server still enforces it) when /meta cannot be loaded", async () => {
    const meta = vi.fn().mockRejectedValue(new ApiError(500, "internal_error", "boom"));
    setup(undefined, meta);
    await cell(2);
    await waitFor(() => expect(meta).toHaveBeenCalled());
    expect(within(screen.getByLabelText("Measure to edit")).getAllByRole("option")).toHaveLength(5);
    expect(screen.queryByText(/switched off on this server/)).not.toBeInTheDocument();
  });

  it("typed demand values are never dropped silently when the policy arrives late; they can be discarded", async () => {
    let resolveMeta: (v: unknown) => void = () => {};
    const meta = vi.fn().mockReturnValue(new Promise((r) => { resolveMeta = r; }));
    setup(undefined, meta);
    await userEvent.selectOptions(await screen.findByLabelText("Measure to edit"), "demand_mw");
    await userEvent.type(await cell(2), "9");
    await act(async () => { resolveMeta(metaBody({ allow_demand_entry: false })); });
    expect(await screen.findByText("Demand values will not be saved")).toBeInTheDocument();
    expect(screen.getByText(/1 typed demand value\(s\) will not be saved/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Discard them" }));
    await waitFor(() => expect(screen.queryByText("Demand values will not be saved")).not.toBeInTheDocument());
  });
});
