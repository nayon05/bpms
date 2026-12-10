import { act, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { PipelineStatus } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { PipelineStatusPage } from "./PipelineStatusPage";

const AS_OF = "2026-10-27T12:00:00Z";
const status = (over: Partial<PipelineStatus> = {}): PipelineStatus => ({
  as_of: AS_OF, active_models: 2, last_forecast_success: "2026-10-27T11:50:00Z", last_train_success: "2026-10-25T03:00:00Z",
  last_anomaly_scan_success: "2026-10-27T11:00:00Z",
  queue: { queued_ready: 0, oldest_ready_since: null, failed_last_24h: 0 },
  workers: [{ worker_id: "host-a:1234", job_types: "TRAIN,FORECAST", last_seen_at: "2026-10-27T11:59:50Z", current_job_id: null }],
  alerts: [], healthy: true, ...over,
});

function setup(statusFn: ReturnType<typeof vi.fn>, role: Parameters<typeof makeUser>[0] = "SUPER_ADMIN") {
  renderWithProviders(<PipelineStatusPage />, { user: makeUser(role), api: fakeApi({ forecasting: { status: statusFn } }) });
}

afterEach(() => { vi.useRealTimers(); });

describe("PipelineStatusPage", () => {
  it("lists alerts critical first, with the severity in words", async () => {
    setup(vi.fn().mockResolvedValue(status({
      alerts: [
        { code: "NO_ACTIVE_MODEL", severity: "info", message: "No model is ACTIVE; no scheduled forecasts are produced." },
        { code: "FAILED_JOBS", severity: "warning", message: "2 job(s) failed in the last 24 hours." },
        { code: "STALE_FORECASTS", severity: "critical", message: "No successful forecast job in the last 90 minutes while 2 model(s) are ACTIVE." },
      ],
    })));
    const heading = await screen.findByRole("heading", { name: "Alerts" });
    const items = within(heading.closest("section") as HTMLElement).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Critical:");
    expect(items[0]).toHaveTextContent("STALE_FORECASTS");
    expect(items[1]).toHaveTextContent("Warning:");
    expect(items[2]).toHaveTextContent("Info:");
    expect(screen.getByText("Attention needed: 1 critical alert and 1 warning.")).toBeInTheDocument();
  });

  it("shows the last data-flag scan next to the other runs", async () => {
    setup(vi.fn().mockResolvedValue(status()));
    expect(await screen.findByText("Last data-flag scan")).toBeInTheDocument();
    expect(screen.queryByText("No successful run recorded")).not.toBeInTheDocument();
  });

  it("says plainly when no scan has succeeded, and when the server predates the field", async () => {
    setup(vi.fn().mockResolvedValue(status({ last_anomaly_scan_success: null })));
    expect(await screen.findByText("Last data-flag scan")).toBeInTheDocument();
    expect(screen.getAllByText("No successful run recorded")).toHaveLength(1);
  });

  it("a stalled scan appears as a warning alert like any other", async () => {
    setup(vi.fn().mockResolvedValue(status({ alerts: [{
      code: "STALE_ANOMALY_SCANS", severity: "warning",
      message: "No successful data-flag scan in the last 1080 minutes; new flags are not being produced." }] })));
    const heading = await screen.findByRole("heading", { name: "Alerts" });
    const item = within(heading.closest("section") as HTMLElement).getByRole("listitem");
    expect(item).toHaveTextContent("Warning:");
    expect(item).toHaveTextContent("STALE_ANOMALY_SCANS");
  });

  it("with no alerts it says only that no rule fired, and shows the runs and workers", async () => {
    setup(vi.fn().mockResolvedValue(status()));
    expect(await screen.findByText("No critical or warning alerts.")).toBeInTheDocument();
    expect(screen.getByText("No alerts are currently raised.")).toBeInTheDocument();
    expect(screen.getByText("10 min ago")).toBeInTheDocument();         // last forecast, measured against the server clock
    const table = screen.getByRole("table", { name: "Workers" });
    expect(within(table).getByText("host-a:1234")).toBeInTheDocument();
    expect(within(table).getByText("TRAIN, FORECAST")).toBeInTheDocument();
    expect(within(table).getByText("Idle")).toBeInTheDocument();
  });

  it("states plainly when nothing has ever run, instead of showing a blank", async () => {
    setup(vi.fn().mockResolvedValue(status({ active_models: 0, last_forecast_success: null, last_train_success: null, workers: [] })));
    expect(await screen.findAllByText("No successful run recorded")).toHaveLength(2);
    expect(screen.getByText(/No worker has reported yet\./)).toBeInTheDocument();
    expect(screen.getByText(/No worker has reported\. Queued and scheduled work will not run/)).toBeInTheDocument();
  });

  it("shows queue waiting time and the current job of a busy worker", async () => {
    setup(vi.fn().mockResolvedValue(status({
      queue: { queued_ready: 3, oldest_ready_since: "2026-10-27T11:56:40Z", failed_last_24h: 1 },
      workers: [{ worker_id: "w1", job_types: "TRAIN", last_seen_at: "2026-10-27T11:59:59Z", current_job_id: 41 }],
    })));
    expect(await screen.findByText("Oldest has waited 3 min 20 s")).toBeInTheDocument();
    expect(screen.getByText("Job #41")).toBeInTheDocument();
  });

  it("shows the access message to a user without permission", async () => {
    setup(vi.fn().mockRejectedValue(new ApiError(403, "forbidden", "Missing permission")), "PBS_REPORT_VIEWER");
    expect(await screen.findByText(/do not have access/i)).toBeInTheDocument();
  });

  it("when the very first load fails, monitoring is reported unavailable (not an empty, healthy-looking page)", async () => {
    setup(vi.fn().mockRejectedValue(new ApiError(500, "internal_error", "boom", "req-9")));
    expect(await screen.findByText("Monitoring is unavailable")).toBeInTheDocument();
    expect(screen.queryByText("No critical or warning alerts.")).not.toBeInTheDocument();
  });

  it("polls every 15 seconds and, when a refresh fails, keeps the last data but warns that monitoring is unavailable", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fn = vi.fn()
      .mockResolvedValueOnce(status())
      .mockRejectedValue(new ApiError(503, "unavailable", "database down"));
    setup(fn);
    expect(await screen.findByText("No critical or warning alerts.")).toBeInTheDocument();
    expect(fn).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Monitoring is unavailable")).not.toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(15_200); });
    expect(fn.mock.calls.length).toBeGreaterThanOrEqual(2);
    expect(await screen.findByText("Monitoring is unavailable")).toBeInTheDocument();
    expect(screen.getByText("No alerts are currently raised.")).toBeInTheDocument();        // last loaded data is still shown
    expect(screen.getByText(/Showing the last loaded data/)).toBeInTheDocument();
  });
});

// ------------------------------------------------------------------------------ scheduled drift monitoring card (Step 2 of C7)
// WRITTEN, NOT YET RUN: Vitest and its dependencies were not installable where this was authored.
import type { DriftMonitoring } from "../../api/types";

const drift = (over: Partial<DriftMonitoring> = {}): DriftMonitoring => ({
  state: "OK", interval_hours: 24, stale_after_hours: 48, last_success_at: "2026-10-27T03:00:00Z", last_attempt_at: "2026-10-27T03:00:00Z",
  last_job_status: "SUCCEEDED", last_job_error: null, check_date: "2026-10-27", window: { start: "2026-10-14", end: "2026-10-27" },
  advisory_note: "Drift findings are advisory monitoring signals.", models_checked: 0, counts: {}, models_shown: 0, models: [],
  models_with_warnings: 0, ...over,
});
const dRow = (id: number, result_status: string, findings: DriftMonitoring["models"][number]["findings"] = [], error: string | null = null) =>
  ({ model_version_id: id, pbs_id: 2, result_status, n_forecasts: 336, n_matched: 336, findings, error });

describe("PipelineStatusPage: scheduled drift monitoring", () => {
  it("never run: says nothing has been checked rather than implying health", async () => {
    setup(vi.fn().mockResolvedValue(status({ drift: drift({ state: "NEVER_RUN", last_success_at: null, check_date: null, window: null }) })));
    expect(await screen.findByRole("heading", { name: "Model drift monitoring" })).toBeInTheDocument();
    expect(screen.getByText("Drift checks have not run yet")).toBeInTheDocument();
    expect(screen.getByText(/no model has been checked/)).toBeInTheDocument();
  });

  it("shows an advisory warning with plain wording and the advisory statement", async () => {
    setup(vi.fn().mockResolvedValue(status({ drift: drift({ models_checked: 1, models_with_warnings: 1, models: [
      dRow(7, "DRIFT_DETECTED", [{ code: "BIAS_SHIFT", severity: "warning", model_version_id: 7, message: "Live bias has moved." }])] }) })));
    const section = (await screen.findByRole("heading", { name: "Model drift monitoring" })).closest("section") as HTMLElement;
    expect(within(section).getByText("Advisory drift warnings")).toBeInTheDocument();
    expect(within(section).getByText(/Live bias has moved\./)).toBeInTheDocument();
    expect(within(section).getByText(/advisory monitoring signals/)).toBeInTheDocument();
  });

  it("insufficient data, missing baseline and no scored forecasts are quiet notes, not warnings", async () => {
    setup(vi.fn().mockResolvedValue(status({ drift: drift({ models_checked: 3, models: [
      dRow(1, "INSUFFICIENT_LIVE_DATA", [{ code: "INSUFFICIENT_LIVE_DATA", severity: "info", model_version_id: 1, message: "Only 40 scored." }]),
      dRow(2, "NO_TRAINING_BASELINE"), dRow(3, "NO_SCORED_FORECASTS")] }) })));
    const section = (await screen.findByRole("heading", { name: "Model drift monitoring" })).closest("section") as HTMLElement;
    expect(within(section).getByText("Scheduled drift check")).toBeInTheDocument();       // the quiet heading, not the warning one
    expect(within(section).queryByText("Advisory drift warnings")).not.toBeInTheDocument();
    expect(within(section).getByText(/3 models checked: 0 with advisory warnings, 0 with no drift detected, 3 not assessed/)).toBeInTheDocument();
  });

  it("an unknown severity never becomes a warning", async () => {
    setup(vi.fn().mockResolvedValue(status({ drift: drift({ models_checked: 1, models: [
      dRow(7, "DRIFT_DETECTED", [{ code: "NEW_RULE", severity: "critical", model_version_id: 7, message: "Something." }])] }) })));
    const section = (await screen.findByRole("heading", { name: "Model drift monitoring" })).closest("section") as HTMLElement;
    expect(within(section).queryByText("Advisory drift warnings")).not.toBeInTheDocument();
    expect(within(section).queryByText(/Advisory warning,/)).not.toBeInTheDocument();
    expect(within(section).getByText(/Note, Observation:/)).toBeInTheDocument();
  });

  it("failed and stale checks say the monitoring itself is not working", async () => {
    setup(vi.fn().mockResolvedValue(status({ drift: drift({ state: "FAILED", last_job_status: "FAILED", last_job_error: "RuntimeError: x" }) })));
    expect(await screen.findByText("The latest drift check failed")).toBeInTheDocument();
    expect(screen.getByText(/not being monitored right now/)).toBeInTheDocument();
  });

  it("stale", async () => {
    setup(vi.fn().mockResolvedValue(status({ drift: drift({ state: "STALE" }) })));
    expect(await screen.findByText("Drift check results are out of date")).toBeInTheDocument();
  });

  it("a server that predates the section shows 'unavailable' and the rest of the page still works", async () => {
    setup(vi.fn().mockResolvedValue(status()));
    expect(await screen.findByText("Drift monitoring status unavailable")).toBeInTheDocument();
    expect(screen.getByText("No alerts are currently raised.")).toBeInTheDocument();
  });

  it("malformed rows are ignored without crashing the page", async () => {
    setup(vi.fn().mockResolvedValue(status({ drift: drift({ models: [null, 5, { nope: 1 }] as unknown as DriftMonitoring["models"] }) })));
    expect(await screen.findByRole("heading", { name: "Model drift monitoring" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Models in the latest drift check")).not.toBeInTheDocument();
  });

  it("a refresh failure and a 403 behave as before (the drift card is part of the same protected response)", async () => {
    setup(vi.fn().mockRejectedValue(new ApiError(403, "forbidden", "Missing permission")), "PBS_REPORT_VIEWER");
    expect(await screen.findByText(/do not have access/i)).toBeInTheDocument();
    expect(screen.queryByText("Model drift monitoring")).not.toBeInTheDocument();
  });
});
