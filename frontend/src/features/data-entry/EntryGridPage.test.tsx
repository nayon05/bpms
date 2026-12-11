import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Entry, EntrySummary, EntrySummaryGrid, EntrySummaryPbs, EntrySummaryPeriod, Page } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { EntryGridPage } from "./EntryGridPage";

// 2026-11-01, server time 11:10 Asia/Dhaka: 09:00 is late (deadline 10:15), 10:00 on time (deadline 11:15), 11:00 not ended.
const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 200, offset: 0 });
const hh = (h: number) => String(h).padStart(2, "0");
const period = (h: number, state: EntrySummaryPeriod["state"]): EntrySummaryPeriod => ({
  period_number: h + 1, label: `${hh(h)}:00`, start_at: `2026-11-01T${hh(h)}:00:00+06:00`, end_at: `2026-11-01T${hh(h + 1)}:00:00+06:00`,
  deadline_at: `2026-11-01T${hh(h + 1)}:15:00+06:00`, state,
});
const P9 = period(9, "ENDED_LATE");
const P10 = period(10, "ENDED_ON_TIME_WINDOW");
const P11 = period(11, "NOT_ENDED");
const counts = (over: Partial<NonNullable<EntrySummaryGrid["counts"]>> = {}) => ({
  feeders: 2, cells: 2, not_entered: 2, late: 0, not_open: 0, draft: 0, submitted: 0, approved: 0, corrected: 0, locked: 0, ...over,
});
const gridOf = (id: number, code: string, feeders: [number, string][], c = counts()): EntrySummaryGrid => ({
  grid_id: id, grid_code: code, grid_name: `Grid ${code}`, counts: c,
  feeders: feeders.map(([fid, fcode]) => ({ feeder_id: fid, feeder_code: fcode, assignment_id: fid + 100 })),
});
const pbsOf = (id: number, code: string, grids: EntrySummaryGrid[], periods = [P10], over: Partial<EntrySummaryPbs> = {}): EntrySummaryPbs => ({
  pbs_id: id, pbs_code: code, pbs_name: `PBS ${code}`, zone_id: 1, schedule_missing: false, schedule_version_id: 1, period_minutes: 60,
  periods, counts: counts(), grids, ...over,
});
const summaryOf = (pbs: EntrySummaryPbs[]): EntrySummary => ({
  on: "2026-11-01", server_time: "2026-11-01T11:10:00+06:00", zone_id: 1, hour_from: 10, hour_to: 10, pbs,
});
const entry = (id: number, feeder: number, h: number, status: string, value: string | null = "12.400", over: Partial<Entry> = {}): Entry => ({
  id, assignment_id: feeder + 100, feeder_id: feeder, pbs_id: 7, entry_date: "2026-11-01", entry_hour: h,
  received_from_grid_mw: value, local_generation_mw: "3.000", loadshed_mw: "0.500", demand_mw: value === null ? null : "16.100", loss_mw: "0.200",
  demand_source: "DERIVED", status, version: 2, entered_by: 1, updated_by: 1, submitted_by: null, submitted_at: null, approved_by: null,
  approved_at: null, created_at: "", updated_at: "", period_start_at: `2026-11-01T${hh(h - 6)}:00:00Z`, ...over,
} as Entry);

const ONE_GRID = summaryOf([pbsOf(7, "PA", [gridOf(1, "G1", [[1, "F1"], [2, "F2"]])], [P9, P10, P11])]);
const TWO_GRIDS = summaryOf([pbsOf(7, "PA", [gridOf(1, "G1", [[1, "F1"], [2, "F2"]]), gridOf(2, "G2", [[4, "F4"]])])]);
const ZONE = summaryOf([
  pbsOf(7, "PA", [gridOf(1, "G1", [[1, "F1"], [2, "F2"]], counts({ draft: 1 }))], [P10], { counts: counts({ draft: 1 }) }),
  pbsOf(8, "PB", [gridOf(1, "G1", [[3, "F3"]], counts({ feeders: 1, cells: 1, not_entered: 1 }))]),
]);

interface SetupOpts {
  summary?: EntrySummary; entries?: Record<number, Entry[]>; user?: ReturnType<typeof makeUser>; route?: string;
  bulk?: ReturnType<typeof vi.fn>; meta?: Record<string, unknown>; zones?: { id: number; code: string; name: string }[];
}
const RESULT = { results: [], created: 0, updated: 0, unchanged: 0, rejected: 0 };
const rebUser = () => ({ ...makeUser("REB_OPERATOR", null), scope: "ALL" as const, pbs_id: null, scope_pbs_id: null });

function setup(o: SetupOpts = {}) {
  const body = o.summary ?? ONE_GRID;
  // like the server: a chosen PBS narrows the answer to that PBS
  const summary = vi.fn((q: { pbs_id?: number | null }) => Promise.resolve(q.pbs_id ? { ...body, pbs: body.pbs.filter((p) => p.pbs_id === q.pbs_id) } : body));
  const list = vi.fn((q: { pbs_id?: number }) => Promise.resolve(page(o.entries?.[q.pbs_id ?? 0] ?? [])));
  const bulk = o.bulk ?? vi.fn().mockResolvedValue(RESULT);
  const transition = vi.fn().mockResolvedValue({});
  const api = fakeApi({
    zones: { list: vi.fn().mockResolvedValue(page(o.zones ?? [{ id: 1, code: "ZA", name: "Zone A" }, { id: 2, code: "ZB", name: "Zone B" }])) },
    pbs: { list: vi.fn().mockResolvedValue(page([{ id: 7, code: "PA", name: "PBS PA", zone_id: 1 }, { id: 8, code: "PB", name: "PBS PB", zone_id: 1 }])) },
    feeders: { list: vi.fn().mockResolvedValue(page([])) },
    grids: { list: vi.fn().mockResolvedValue(page([])) },
    entries: { summary, list, bulk, transition },
    meta: vi.fn().mockResolvedValue({ business_timezone: "Asia/Dhaka", bulk_entry_max_items: 200, target_approval_require_distinct_user: false, report_default_statuses: ["APPROVED"], ...o.meta }),
  });
  renderWithProviders(<EntryGridPage />, { user: o.user ?? makeUser("PBS_OPERATOR"), api, dataRouter: true, route: o.route ?? "/?date=2026-11-01&from=10" });
  return { summary, list, bulk, transition };
}

const input = (label: string) => screen.findByLabelText(new RegExp(`^${label}`));
afterEach(() => window.localStorage.clear());

describe("EntryGridPage, PBS operator: one Grid of the own PBS", () => {
  it("chooses the only Grid, lists feeder x period rows with every measure and previews demand", async () => {
    const { summary } = setup({ entries: { 7: [entry(10, 1, 9, "SUBMITTED")] } });
    expect(await input("F1, 09:00, Received from grid")).toHaveAttribute("aria-readonly", "true");      // submitted
    expect(await input("F1, 09:00, Received from grid")).toHaveValue("12.400");
    expect(await input("F2, 09:00, Received from grid")).not.toHaveAttribute("aria-readonly", "true");
    expect(await input("F2, 11:00, Received from grid")).toHaveAttribute("aria-readonly", "true");      // not ended
    expect(screen.getAllByText(/Opens 12:00/).length).toBeGreaterThan(0);
    expect(summary).toHaveBeenCalledWith(expect.objectContaining({ zone_id: null, pbs_id: null, on: "2026-11-01", hour_from: 10, hour_to: 10 }));
    expect(screen.getByLabelText("PBS (from your account)")).toHaveValue("PA – PBS PA");
    expect(screen.queryByLabelText("Zone (required)")).not.toBeInTheDocument();
    await userEvent.type(await input("F2, 10:00, Received from grid"), "120");
    await userEvent.type(await input("F2, 10:00, Local generation"), "80");
    await userEvent.type(await input("F2, 10:00, Load shed"), "10");
    expect(screen.getByLabelText("F2, 10:00, demand")).toHaveTextContent("210.000");                  // a new row's blank loss is 0
    await userEvent.type(await input("F2, 10:00, Loss"), "5");
    expect(screen.getByLabelText("F2, 10:00, demand")).toHaveTextContent("215.000");
  });

  it("saves only the changed fields of every edited row, by period start, never demand", async () => {
    const { bulk } = setup({ entries: { 7: [entry(10, 1, 10, "DRAFT")] } });
    await userEvent.type(await input("F2, 10:00, Received from grid"), "7.5");
    const draft = await input("F1, 10:00, Loss");
    await userEvent.clear(draft);
    await userEvent.type(draft, "0.3");
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(2\)/i }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
    const items = bulk.mock.calls[0]?.[0] as Record<string, unknown>[];
    expect(items).toEqual(expect.arrayContaining([
      { feeder_id: 2, entry_date: "2026-11-01", period_start_at: P10.start_at, received_from_grid_mw: "7.5" },
      { feeder_id: 1, entry_date: "2026-11-01", period_start_at: P10.start_at, loss_mw: "0.3" },
    ]));
    expect(items.every((i) => !("demand_mw" in i))).toBe(true);
    expect(bulk.mock.calls[0]?.[1]).toBeUndefined();                                                   // nothing late
  });

  it("asks for a late reason only when a late row is edited, and sends it", async () => {
    const { bulk } = setup();
    await userEvent.type(await input("F1, 10:00, Received from grid"), "5");
    expect(screen.queryByLabelText("Reason for late entry")).not.toBeInTheDocument();
    await userEvent.type(await input("F1, 09:00, Received from grid"), "6");
    const reason = await screen.findByLabelText("Reason for late entry");
    expect(screen.getByRole("button", { name: /save drafts \(2\)/i })).toBeDisabled();
    await userEvent.type(reason, "link down");
    expect(await screen.findByText(/reason is too short/i)).toBeInTheDocument();
    await userEvent.type(reason, " for hours");
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(2\)/i }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
    expect(bulk.mock.calls[0]?.[1]).toBe("link down for hours");
  });

  it("blocks saving on an invalid value and keeps rejected values after a save", async () => {
    const bulk = vi.fn().mockResolvedValue({ ...RESULT, results: [{ index: 0, outcome: "rejected", entry_id: null, error: { code: "conflict", message: "Only DRAFT entries can be edited" } }] });
    setup({ bulk });
    await userEvent.type(await input("F1, 10:00, Load shed"), "-1");
    expect(await screen.findByText("Some values are not valid")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /save drafts/i })).toBeDisabled();
    const shed = await input("F1, 10:00, Load shed");
    await userEvent.clear(shed);
    await userEvent.type(shed, "2");
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(1\)/i }));
    expect(await screen.findByText(/F1, 10:00: Only DRAFT entries can be edited/)).toBeInTheDocument();
    expect(await input("F1, 10:00, Load shed")).toHaveValue("2");
  });

  it("saves in batches no larger than the server's limit", async () => {
    const { bulk } = setup({ meta: { bulk_entry_max_items: 1 } });
    await userEvent.type(await input("F1, 10:00, Received from grid"), "1");
    await userEvent.type(await input("F2, 10:00, Received from grid"), "2");
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(2\)/i }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(2));
  });

  it("with several Grids asks for one, then shows only its feeders and remembers it", async () => {
    setup({ summary: TWO_GRIDS });
    expect(await screen.findByText("Choose a Grid to start")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Grid (required)"), "2");
    expect(await input("F4, 10:00, Received from grid")).toBeInTheDocument();
    expect(screen.queryByLabelText(/^F1, 10:00/)).not.toBeInTheDocument();
    expect(window.localStorage.getItem("bpms.entry.grid.1")).toBe("2");
  });

  it("opens on the remembered Grid while it still feeds the PBS", async () => {
    window.localStorage.setItem("bpms.entry.grid.1", "2");
    setup({ summary: TWO_GRIDS });
    expect(await input("F4, 10:00, Received from grid")).toBeInTheDocument();
  });

  it("submits the drafts in view with their current versions", async () => {
    const draft = entry(10, 1, 10, "DRAFT", "5.000", { version: 4 });
    const s = summaryOf([pbsOf(7, "PA", [gridOf(1, "G1", [[1, "F1"]], counts({ feeders: 1, cells: 1, not_entered: 0, draft: 1 }))])]);
    const { transition } = setup({ summary: s, entries: { 7: [draft, entry(11, 1, 9, "DRAFT", "6.000")] } });
    await userEvent.click(await screen.findByRole("button", { name: "Submit drafts in view (1)" }));
    await waitFor(() => expect(transition).toHaveBeenCalledTimes(1));                                  // 09:00 is outside the chosen hour
    expect(transition).toHaveBeenCalledWith(10, { action: "SUBMIT", version: 4 });
    expect(await screen.findByText(/1 submitted for approval/)).toBeInTheDocument();
  });

  it("discarding edits restores the saved values", async () => {
    setup({ entries: { 7: [entry(10, 1, 10, "DRAFT", "5.000")] } });
    const c = await input("F1, 10:00, Received from grid");
    await userEvent.clear(c);
    await userEvent.type(c, "99");
    await userEvent.click(screen.getByRole("button", { name: "Discard edits" }));
    expect(await input("F1, 10:00, Received from grid")).toHaveValue("5.000");
  });

  it("keeps a future date read-only", async () => {
    setup({ route: "/?date=2099-01-01&from=10" });
    expect(await screen.findByText("Future date")).toBeInTheDocument();
    expect(await input("F1, 10:00, Received from grid")).toHaveAttribute("aria-readonly", "true");
  });

  it("a 30-minute schedule gives two rows for one hour, saved by their period start", async () => {
    const half = (m: number): EntrySummaryPeriod => ({
      period_number: 21 + m / 30, label: `10:${m ? "30" : "00"}`, start_at: `2026-11-01T10:${m ? "30" : "00"}:00+06:00`,
      end_at: m ? "2026-11-01T11:00:00+06:00" : "2026-11-01T10:30:00+06:00", deadline_at: m ? "2026-11-01T11:15:00+06:00" : "2026-11-01T10:45:00+06:00",
      state: m ? "ENDED_ON_TIME_WINDOW" : "ENDED_LATE",
    });
    const { bulk } = setup({ summary: summaryOf([pbsOf(7, "PA", [gridOf(1, "G1", [[1, "F1"]])], [half(0), half(30)], { period_minutes: 30 })]) });
    await userEvent.type(await input("F1, 10:30, Received from grid"), "4");
    expect(screen.getByLabelText(/^F1, 10:00, Received from grid/)).toHaveAccessibleName(/late/);
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(1\)/i }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
    expect(bulk.mock.calls[0]?.[0]).toEqual([{ feeder_id: 1, entry_date: "2026-11-01", period_start_at: "2026-11-01T10:30:00+06:00", received_from_grid_mw: "4" }]);
  });

  it("marks a historical demand typed by an operator as entered", async () => {
    setup({ entries: { 7: [entry(10, 1, 10, "APPROVED", "6.000", { demand_mw: "12.000", demand_source: "ENTERED" })] } });
    const demand = await screen.findByLabelText("F1, 10:00, demand");
    expect(demand).toHaveTextContent("12.000");
    expect(demand).toHaveTextContent("entered");
    expect(screen.getByLabelText("F2, 10:00, demand")).toHaveTextContent("—");                          // missing is never zero
  });

  it("explains a PBS without an operational schedule instead of showing zeros", async () => {
    setup({ summary: summaryOf([pbsOf(7, "PA", [gridOf(1, "G1", [[1, "F1"]], null as never)], [], { schedule_missing: true, counts: null, period_minutes: null, schedule_version_id: null })]) });
    expect(await screen.findByText("No operational schedule")).toBeInTheDocument();
    expect(screen.getByText("No operational schedule on this date")).toBeInTheDocument();
  });
});

describe("EntryGridPage, REB operator: one Zone at a time", () => {
  it("asks for a Zone first and loads nothing until one is chosen", async () => {
    const { summary } = setup({ user: rebUser(), summary: ZONE, route: "/?" });
    expect(await screen.findByText("Choose a Zone to start")).toBeInTheDocument();
    expect(summary).not.toHaveBeenCalled();
    await userEvent.selectOptions(await screen.findByLabelText("Zone (required)"), "1");
    await waitFor(() => expect(summary).toHaveBeenCalledWith(expect.objectContaining({ zone_id: 1, pbs_id: null })));
    expect(window.localStorage.getItem("bpms.entry.zone.1")).toBe("1");
  });

  it("shows several PBS collapsed with their counts and loads a PBS's entries only when it is opened", async () => {
    window.localStorage.setItem("bpms.entry.zone.1", "1");
    const { list } = setup({ user: rebUser(), summary: ZONE });
    const pa = await screen.findByRole("button", { name: /PA – PBS PA/ });
    expect(pa).toHaveAttribute("aria-expanded", "false");
    expect(within(pa.closest("section") as HTMLElement).getByText("1 draft")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit drafts (1)" })).toBeInTheDocument();
    expect(list).not.toHaveBeenCalled();
    await userEvent.click(pa);
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ pbs_id: 7, date_from: "2026-11-01" })));
    await userEvent.click(await screen.findByRole("button", { name: /Grid G1/ }));
    expect(await input("F1, 10:00, Received from grid")).toBeInTheDocument();
    expect(screen.queryByLabelText(/^F3, 10:00/)).not.toBeInTheDocument();                           // PB stays collapsed
  });

  it("keeps edits of a collapsed PBS, counts them as not shown and saves them", async () => {
    window.localStorage.setItem("bpms.entry.zone.1", "1");
    const { bulk } = setup({ user: rebUser(), summary: ZONE });
    await screen.findByRole("option", { name: "PA – PBS PA" });                                         // the Zone's PBS have loaded
    await userEvent.selectOptions(screen.getByLabelText("PBS"), "7");
    await userEvent.type(await input("F1, 10:00, Received from grid"), "9");
    await userEvent.selectOptions(screen.getByLabelText("PBS"), "");
    expect(await screen.findByText(/1 unsaved \(1 not shown\)/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /save drafts \(1\)/i }));
    await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
  });

  it("opens from a Missing data link: the Zone comes from the PBS, with the link's hours and status", async () => {
    const { summary } = setup({ user: rebUser(), summary: summaryOf([ZONE.pbs[1] as EntrySummaryPbs]), route: "/?pbs=8&grid=1&feeder=3&date=2026-11-01&from=8&to=10&status=NEEDS" });
    await waitFor(() => expect(summary).toHaveBeenCalledWith(expect.objectContaining({ zone_id: 1, pbs_id: 8, on: "2026-11-01", hour_from: 8, hour_to: 10 })));
    expect(await input("F3, 10:00, Received from grid")).toBeInTheDocument();                         // one PBS: open
    expect(screen.getByLabelText("Status")).toHaveValue("NEEDS");
  });

  it("asks before a date change discards unsaved edits", async () => {
    setup();
    await userEvent.type(await input("F1, 10:00, Received from grid"), "9");
    fireEvent.change(screen.getByLabelText("Date"), { target: { value: "2026-10-31" } });
    expect(await screen.findByText("Discard unsaved changes?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Discard and continue" }));
    expect(screen.getByLabelText("Date")).toHaveValue("2026-10-31");
  });

  it("does not draw a section that would pass the row limit", async () => {
    window.localStorage.setItem("bpms.entry.zone.1", "1");
    const periods = Array.from({ length: 24 }, (_, h) => period(h, "ENDED_ON_TIME_WINDOW"));
    const feeders = Array.from({ length: 25 }, (_, i): [number, string] => [i + 1, `F${i + 1}`]);
    const big = summaryOf([pbsOf(7, "PA", [gridOf(1, "G1", feeders), gridOf(2, "G2", feeders.map(([id, c]) => [id + 100, `${c}b`]))], periods)]);
    setup({ user: rebUser(), summary: big });
    expect(await screen.findByText("Not drawn")).toBeInTheDocument();                                   // 2 x 25 x 24 = 1,200 > 1,000
    expect(screen.getByText(/600 rows on screen \(limit 1000\)/)).toBeInTheDocument();
  });
});
