import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { Feeder, Page, Pbs, TargetDefinition, TrainingRun } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { TrainingRunsPage } from "./TrainingRunsPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 25, offset: 0 });
const run = (over: Partial<TrainingRun>): TrainingRun => ({
  id: 1, target_definition_id: 3, pbs_id: 5, status: "SUCCEEDED", requested_by: 1, job_id: 1, date_from: "2026-07-01", date_to: "2026-10-01",
  model_name: "hist_gbr", data_cutoff: null, dataset_hash: null, dataset_policy: null, metrics: null, error: null, model_version_id: 12,
  created_at: "2026-10-26T09:00:00+06:00", started_at: "2026-10-26T09:00:05+06:00", finished_at: "2026-10-26T09:03:25+06:00", ...over,
});
const pbsRow = { id: 5, zone_id: 1, code: "P5", name: "Pbs Five" } as unknown as Pbs;
const feederRow = { id: 8, grid_id: 1, code: "F8", name: "Feeder Eight", is_active: true } as unknown as Feeder;
const target = { id: 3, name: "Demand", version: 1, status: "APPROVED" } as unknown as TargetDefinition;

function setup(runs: TrainingRun[], opts: { request?: ReturnType<typeof vi.fn>; targets?: TargetDefinition[]; role?: Parameters<typeof makeUser>[0]; list?: ReturnType<typeof vi.fn> } = {}) {
  const list = opts.list ?? vi.fn().mockResolvedValue(page(runs));
  const request = opts.request ?? vi.fn().mockResolvedValue(run({ id: 99, status: "QUEUED", model_version_id: null }));
  const targetsList = vi.fn().mockResolvedValue(page(opts.targets ?? [target]));
  const api = fakeApi({
    forecasting: { trainingRuns: { list, request }, targets: { list: targetsList } },
    pbs: { list: vi.fn().mockResolvedValue(page([pbsRow])) },
    feeders: { list: vi.fn().mockResolvedValue(page([feederRow])) },
    holidayCoverage: { overview: vi.fn().mockResolvedValue({ current: null, versions: [], calendar_revision: 0, holidays_in_coverage: 0 }),
                       change: vi.fn() },
  });
  renderWithProviders(<TrainingRunsPage />, { user: makeUser(opts.role ?? "SUPER_ADMIN"), api });
  return { list, request, targetsList };
}

afterEach(() => { vi.useRealTimers(); });

async function fillMinimal(dialog: HTMLElement) {
  await userEvent.selectOptions(within(dialog).getByLabelText(/target definition/i), "3");
  await within(dialog).findByRole("option", { name: "F8 Feeder Eight" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Feeder"), "8");  // GF-11: models are trained per feeder
}

describe("TrainingRunsPage", () => {
  it("viewers can follow runs but cannot start them", async () => {
    setup([run({})], { role: "PBS_REPORT_VIEWER" });
    expect(await screen.findByText("#1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /request training/i })).not.toBeInTheDocument();
    expect(screen.getByText(/follow runs here but not start them/i)).toBeInTheDocument();
  });

  it("explains outcomes: a candidate still needs promotion, and a failure shows the recorded error", async () => {
    setup([run({ id: 1 }), run({ id: 2, status: "FAILED", model_version_id: null, error: "InsufficientHistoryError: 20 days" })]);
    expect(await screen.findByText(/Candidate model #12 created; it still has to be promoted/)).toBeInTheDocument();
    expect(screen.getByText("InsufficientHistoryError: 20 days")).toBeInTheDocument();
    expect(screen.getAllByText("3 min 20 s")).toHaveLength(2); // one per run row
  });

  it("shows an empty state and passes the status filter under the backend's parameter name", async () => {
    const { list } = setup([]);
    expect(await screen.findByText("No training runs match these filters.")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Status"), "FAILED");
    await vi.waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ status_filter: "FAILED" })));
  });

  it("request: loads approved targets only and rejects an empty form without calling the API", async () => {
    const { request, targetsList } = setup([]);
    await userEvent.click(await screen.findByRole("button", { name: /request training/i }));
    const dialog = screen.getByRole("dialog", { name: "Request a training run" });
    await vi.waitFor(() => expect(targetsList).toHaveBeenCalledWith(expect.objectContaining({ status: "APPROVED" })));
    await userEvent.click(within(dialog).getByRole("button", { name: "Queue training" }));
    expect((await within(dialog).findAllByText("Required")).length).toBe(2);
    expect(request).not.toHaveBeenCalled();
  });

  it("request: sends only what was entered and closes the dialog", async () => {
    const { request } = setup([]);
    await userEvent.click(await screen.findByRole("button", { name: /request training/i }));
    const dialog = screen.getByRole("dialog", { name: "Request a training run" });
    await within(dialog).findByRole("option", { name: "Demand v1" });
    await fillMinimal(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Queue training" }));
    expect(request).toHaveBeenCalledWith({ target_definition_id: 3, feeder_id: 8, model_name: "hist_gbr" });
    await vi.waitFor(() => expect(screen.queryByRole("dialog", { name: "Request a training run" })).not.toBeInTheDocument());
  });

  it("request: advanced overrides are validated against the backend bounds", async () => {
    const { request } = setup([]);
    await userEvent.click(await screen.findByRole("button", { name: /request training/i }));
    const dialog = screen.getByRole("dialog", { name: "Request a training run" });
    await within(dialog).findByRole("option", { name: "Demand v1" });
    await fillMinimal(dialog);
    await userEvent.type(within(dialog).getByLabelText(/maximum evaluation folds/i), "99");
    await userEvent.click(within(dialog).getByRole("button", { name: "Queue training" }));
    expect(await within(dialog).findByText("Must be at most 20")).toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
  });

  it("request: explains the one-open-run conflict and keeps the dialog open", async () => {
    const request = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "A training run for this target and feeder is already queued or running"));
    setup([], { request });
    await userEvent.click(await screen.findByRole("button", { name: /request training/i }));
    const dialog = screen.getByRole("dialog", { name: "Request a training run" });
    await within(dialog).findByRole("option", { name: "Demand v1" });
    await fillMinimal(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Queue training" }));
    expect(await within(dialog).findByText(/already waiting or running/i)).toBeInTheDocument();
    expect(dialog).toHaveAttribute("open");
  });

  it("request: explains the approval gate when the server blocks an unapproved target", async () => {
    const request = vi.fn().mockRejectedValue(new ApiError(409, "conflict", "Target definition #3 is DRAFT; production training requires APPROVED"));
    setup([], { request });
    await userEvent.click(await screen.findByRole("button", { name: /request training/i }));
    const dialog = screen.getByRole("dialog", { name: "Request a training run" });
    await within(dialog).findByRole("option", { name: "Demand v1" });
    await fillMinimal(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Queue training" }));
    expect(await within(dialog).findByText(/must be approved before any model can be trained/i)).toBeInTheDocument();
  });

  it("request: says so when no target definition is approved", async () => {
    setup([], { targets: [] });
    await userEvent.click(await screen.findByRole("button", { name: /request training/i }));
    const dialog = screen.getByRole("dialog", { name: "Request a training run" });
    expect(await within(dialog).findByText(/blocked until the business approves a target definition/i)).toBeInTheDocument();
  });

  it("polls while a run is open and stops once everything has finished", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const list = vi.fn()
      .mockResolvedValueOnce(page([run({ id: 7, status: "QUEUED", model_version_id: null, started_at: null, finished_at: null })]))
      .mockResolvedValue(page([run({ id: 7, status: "SUCCEEDED" })]));
    setup([], { list });
    expect(await screen.findByText(/A run is in progress/i)).toBeInTheDocument();
    expect(list).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(5100); });
    expect(await screen.findByText(/Candidate model #12 created/)).toBeInTheDocument();
    expect(screen.queryByText(/A run is in progress/i)).not.toBeInTheDocument();
    const calls = list.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
    expect(list.mock.calls.length).toBe(calls);      // no more polling
  });
});

describe("TrainingRunsPage holiday coverage (D-07)", () => {
  it("shows the holiday calendar card to a Super Admin and hides it from a PBS admin", async () => {
    setup([]);
    expect(await screen.findByRole("heading", { name: "Holiday calendar for forecasting" })).toBeInTheDocument();
    expect(await screen.findByText(/new training runs will fail/)).toBeInTheDocument();
  });

  it("hides it from someone without schedules:read", async () => {
    setup([], { role: "PBS_ADMIN" });
    await screen.findByRole("heading", { name: "Training runs" });
    expect(screen.queryByRole("heading", { name: "Holiday calendar for forecasting" })).toBeNull();
  });
});

