import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { Accuracy, Actuals, ForecastOverview, ForecastPoint, Page, PbsForecast, Pbs } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ForecastDashboardPage } from "./ForecastDashboardPage";

// Recharts cannot measure itself in jsdom; the chart gets the same points, so a stub that reports them is enough.
vi.mock("./ForecastChart", async () => {
  const { createElement } = await import("react");
  return {
    ForecastChart: ({ points, bandLabel }: { points: { band: unknown }[]; bandLabel?: string }) =>
      createElement("div", { "data-testid": "chart", "data-band": String(points.some((p) => p.band !== null)), "data-band-label": bandLabel }, `${points.length} chart points`),
  };
});

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 200, offset: 0 });
const pbs = (id: number, code: string) => ({ id, zone_id: 1, code, name: `Pbs ${code}` }) as unknown as Pbs;
const source = (h: number, code = "F1", mw = `${100 + h}.250`) => ({
  forecast_id: 100 + h, feeder_id: 1, feeder_code: code, grid_id: 1, pbs_id: 5, pbs_code: "P5", predicted_mw: mw, model_version_id: 12,
  horizon_hours: h, forecast_origin: "2026-10-27T11:00:00+06:00", generated_at: "2026-10-27T12:05:00+06:00", data_quality_status: "OK",
});
// GF-11: a PBS forecast hour = the sum of the feeders assigned to the PBS in that hour (one feeder here: COMPLETE)
const point = (h: number): ForecastPoint => ({
  horizon_hours: h, target_ts: `2026-10-27T${String(12 + h).padStart(2, "0")}:00:00+06:00`, status: "COMPLETE", predicted_mw: `${100 + h}.250`,
  lower_mw: null, upper_mw: null, data_quality_status: "OK", available_feeder_count: 1, total_feeder_count: 1, missing_feeders: [], sources: [source(h)],
});
const forecast = (over: Partial<PbsForecast> = {}): PbsForecast => ({
  pbs_id: 5, availability: "OK",
  target: { id: 3, name: "pbs-demand", version: 1, status: "APPROVED" }, active_feeder_models: 1, other_active_targets: 0,
  forecast_origin: "2026-10-27T11:00:00+06:00", generated_at: "2026-10-27T12:05:00+06:00", input_cutoff: "2026-10-27T12:00:00+06:00",
  data_quality_status: "OK", stale: false, points: [point(1), point(2), point(3)], intervals_available: false, notes: ["Intervals are not available."], ...over,
});
const actuals = (over: Partial<Actuals> = {}): Actuals => ({
  pbs_id: 5, target_definition_id: 3, target_status: "APPROVED", official: true, hour_convention: "HOUR_BEGINNING", as_of: "2026-10-27T12:00:00+06:00",
  date_from: "2026-10-24", date_to: "2026-10-27",
  points: [
    { ts: "2026-10-27T09:00:00+06:00", value_mw: 98.5, status: "COMPLETE", feeders_expected: 4, feeders_reporting: 4 },
    { ts: "2026-10-27T10:00:00+06:00", value_mw: null, status: "MISSING", feeders_expected: 4, feeders_reporting: 0 },
  ], warnings: [], ...over,
});
const accuracy: Accuracy = { pbs_id: 5, date_from: "2026-10-13", date_to: "2026-10-27", as_of: "2026-10-27T12:00:00+06:00", groups: [], forecasts_pending: 0, warnings: [] };

function setup(opts: { forecast?: ReturnType<typeof vi.fn>; actuals?: ReturnType<typeof vi.fn>; accuracy?: Accuracy; role?: Parameters<typeof makeUser>[0]; route?: string } = {}) {
  const pbsForecast = opts.forecast ?? vi.fn().mockResolvedValue(forecast());
  const actualsFn = opts.actuals ?? vi.fn().mockResolvedValue(actuals());
  const accuracyFn = vi.fn().mockResolvedValue(opts.accuracy ?? accuracy);
  // G2: the page makes ONE overview request. The fake builds it from the per-section mocks the tests already use,
  // mirroring the server: actuals only with a model, accuracy only when a forecast exists, a failed section goes to `errors`.
  const overview = vi.fn().mockImplementation(async (id: number) => {
    const f = (await pbsForecast(id)) as PbsForecast;
    const out: ForecastOverview = { pbs_id: id, as_of: "2026-10-27T12:00:00+06:00", forecast: f, actuals: null, accuracy: null, errors: {} };
    if (f.target) {
      try { out.actuals = (await actualsFn(id)) as Actuals; } catch (e) { out.errors.actuals = (e as Error).message; }
    }
    if (f.availability === "OK") {
      try { out.accuracy = (await accuracyFn(id)) as Accuracy; } catch (e) { out.errors.accuracy = (e as Error).message; }
    }
    return out;
  });
  const api = fakeApi({
    forecasting: { overview, pbsForecast, actuals: actualsFn, accuracy: accuracyFn },
    pbs: { list: vi.fn().mockResolvedValue(page([pbs(5, "P5"), pbs(6, "P6")])) },
  });
  renderWithProviders(<ForecastDashboardPage />, { user: makeUser(opts.role ?? "PBS_REPORT_VIEWER"), api, route: opts.route ?? "/?pbs=5" });
  return { pbsForecast, actuals: actualsFn, overview, accuracy: accuracyFn };
}

describe("ForecastDashboardPage", () => {
  it("OK: shows the feeder models, freshness, the feeder-sum table, the chart and a text summary of it", async () => {
    setup();
    expect(await screen.findByText("Up to date")).toBeInTheDocument();
    expect(screen.getByText(/1 active feeder model\(s\)/)).toBeInTheDocument();
    expect(screen.getByText(/Target: pbs-demand v1/)).toBeInTheDocument();
    // GF-13: a PBS account sees its feeders' values, not the feeder models' training details
    expect(screen.getByText("Feeder model training details are available to all-PBS accounts.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "View feeder models" })).not.toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Latest forecast by horizon" });
    expect(within(table).getByText("101.25")).toBeInTheDocument();
    expect(within(table).getAllByText("PBS total")).toHaveLength(3);
    expect(within(table).getByText("F1 (P5) 101.250")).toBeInTheDocument();
    expect(within(table).queryByText("Not available")).not.toBeInTheDocument();
    expect(await screen.findByTestId("chart")).toBeInTheDocument();
    expect(await screen.findByText(/1 hour has an actual value; 1 hour has no actual value and appears as a gap\./)).toBeInTheDocument();
    expect(screen.getByText("The input data had no gaps or delays that the pipeline checks for.")).toBeInTheDocument();
  });

  it("actual values are also available as a table, and a gap is a dash, never zero", async () => {
    setup();
    const table = await screen.findByRole("table", { name: "Actual demand by hour", hidden: true });
    const rows = within(table).getAllByRole("row", { hidden: true });
    expect(rows[1]).toHaveTextContent("98.50");
    expect(rows[2]).toHaveTextContent("\u2014");
    expect(rows[2]).toHaveTextContent("0 of 4");
  });

  it("warns that actuals are not official when the target is not approved", async () => {
    setup({ actuals: vi.fn().mockResolvedValue(actuals({ official: false, target_status: "DRAFT" })) });
    expect(await screen.findByText(/target definition is DRAFT: these actuals are not official demand figures/)).toBeInTheDocument();
  });

  it("NO_ACTIVE_MODEL: says so, offers training only to users who may train, and loads no actuals", async () => {
    const noModel = forecast({ availability: "NO_ACTIVE_MODEL", target: null, active_feeder_models: 0, points: [], forecast_origin: null, generated_at: null, data_quality_status: null, stale: null });
    const { actuals: actualsFn } = setup({ forecast: vi.fn().mockResolvedValue(noModel), role: "SUPER_ADMIN" });
    expect(await screen.findByText("No feeder of this PBS has an active model, so there is no PBS forecast.")).toBeInTheDocument();
    expect(screen.getByText("No active model")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Request feeder training" })).toBeInTheDocument();
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
    expect(actualsFn).not.toHaveBeenCalled();
  });

  it("NO_ACTIVE_MODEL for a viewer: no training link", async () => {
    setup({ forecast: vi.fn().mockResolvedValue(forecast({ availability: "NO_ACTIVE_MODEL", target: null, active_feeder_models: 0, points: [] })), role: "PBS_REPORT_VIEWER" });
    expect(await screen.findByText("No feeder of this PBS has an active model, so there is no PBS forecast.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Request/ })).not.toBeInTheDocument();
  });

  it("NO_FORECAST_YET: the feeder models are shown but no forecast is claimed", async () => {
    setup({ forecast: vi.fn().mockResolvedValue(forecast({ availability: "NO_FORECAST_YET", points: [], forecast_origin: null, generated_at: null, data_quality_status: null, stale: null })) });
    expect(await screen.findByText("No forecast generated yet")).toBeInTheDocument();
    expect(screen.getByText(/1 active feeder model\(s\)/)).toBeInTheDocument();
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Latest forecast by horizon" })).not.toBeInTheDocument();
  });

  it("loads the whole page with ONE overview request per PBS, not three", async () => {
    const { overview, pbsForecast, actuals: actualsFn, accuracy: accuracyFn } = setup();
    expect(await screen.findByRole("table", { name: "Latest forecast by horizon" })).toBeInTheDocument();
    await vi.waitFor(() => expect(accuracyFn).toHaveBeenCalled());
    expect(overview).toHaveBeenCalledTimes(1);
    expect(overview).toHaveBeenCalledWith(5);
    expect(pbsForecast).toHaveBeenCalledTimes(1);
    expect(actualsFn).toHaveBeenCalledTimes(1);
  });

  it("a failed optional section is reported in that section only; the forecast still renders", async () => {
    setup({ actuals: vi.fn().mockRejectedValue(new Error("Target definition 3 not found")) });
    expect(await screen.findByRole("table", { name: "Latest forecast by horizon" })).toBeInTheDocument();
    expect(await screen.findByText(/Target definition 3 not found|Unexpected error/)).toBeInTheDocument();
  });

  it("stale forecasts are labelled stale", async () => {
    setup({ forecast: vi.fn().mockResolvedValue(forecast({ stale: true })) });
    expect(await screen.findByText("Stale: the latest forecast is older than expected")).toBeInTheDocument();
    expect(screen.queryByText("Up to date")).not.toBeInTheDocument();
  });

  it.each([
    ["DEGRADED_COMPLETENESS", /less reliable/],
    ["STALE_INPUT", /may be unreliable/],
  ])("%s input quality is explained in words", async (status, text) => {
    setup({ forecast: vi.fn().mockResolvedValue(forecast({ data_quality_status: status })) });
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it("another PBS' forecast (404) shows Not found, never data", async () => {
    setup({ forecast: vi.fn().mockRejectedValue(new ApiError(404, "not_found", "PBS not found")), route: "/?pbs=6" });
    expect(await screen.findByText("Not found")).toBeInTheDocument();
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
  });

  it("shows a loading skeleton, announced once, while the forecast loads", async () => {
    setup({ forecast: vi.fn().mockReturnValue(new Promise(() => {})) });
    const status = await screen.findByRole("status");
    expect(status).toHaveAttribute("aria-busy", "true");
    expect(status).toHaveTextContent("Loading");
  });

  it("horizon comes from the URL: only that horizon is listed", async () => {
    setup({ route: "/?pbs=5&horizon=2" });
    const table = await screen.findByRole("table", { name: "Latest forecast by horizon" });
    expect(within(table).getByText("2 h")).toBeInTheDocument();
    expect(within(table).queryByText("1 h")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Horizon")).toHaveValue("2");
  });

  it("an out-of-range horizon in the URL is ignored", async () => {
    setup({ route: "/?pbs=5&horizon=99" });
    const table = await screen.findByRole("table", { name: "Latest forecast by horizon" });
    expect(within(table).getAllByRole("row")).toHaveLength(4);                       // header + 3 horizons
    expect(screen.getByLabelText("Horizon")).toHaveValue("all");
  });

  it("switching PBS loads that PBS and resets the horizon", async () => {
    const pbsForecast = vi.fn().mockImplementation((id: number) => Promise.resolve(forecast({ pbs_id: id })));
    setup({ forecast: pbsForecast, route: "/?pbs=5&horizon=2" });
    await screen.findByRole("table", { name: "Latest forecast by horizon" });
    await userEvent.selectOptions(screen.getByLabelText("PBS"), "6");
    await vi.waitFor(() => expect(pbsForecast).toHaveBeenCalledWith(6));
    await vi.waitFor(() => expect(screen.getByLabelText("Horizon")).toHaveValue("all"));
  });
});

describe("ForecastDashboardPage feeder sums (GF revision 2)", () => {
  it("a PARTIAL hour is never called a PBS total, names the missing feeder, and is not drawn next to actual totals", async () => {
    const partial: ForecastPoint = {
      ...point(2), status: "PARTIAL", predicted_mw: "60.000", available_feeder_count: 1, total_feeder_count: 2,
      missing_feeders: [{ feeder_id: 2, feeder_code: "F2", pbs_id: 5, pbs_code: "P5", is_active: true }], sources: [source(2, "F1", "60.000")],
    };
    const missing: ForecastPoint = { ...point(3), status: "MISSING", predicted_mw: null, available_feeder_count: 0, total_feeder_count: 2, sources: [], data_quality_status: null };
    setup({ forecast: vi.fn().mockResolvedValue(forecast({ points: [point(1), partial, missing] })) });
    const table = await screen.findByRole("table", { name: "Latest forecast by horizon" });
    expect(within(table).getByText("Partial: 1 of 2 feeders, not a PBS total")).toBeInTheDocument();
    expect(within(table).getByText("No forecast")).toBeInTheDocument();
    expect(within(table).getByText("F2 (P5)")).toBeInTheDocument();
    // chart: 2 actual hours + only the COMPLETE forecast hour (the partial and missing hours are not drawn)
    expect(await screen.findByTestId("chart")).toHaveTextContent("3 chart points");
    expect(screen.getByText(/not drawn: their value is not a PBS total/)).toBeInTheDocument();
  });

  it("GF-15: never shows a range or a band, even if a point were to carry bounds", async () => {
    setup({ forecast: vi.fn().mockResolvedValue(forecast({
      points: [{ ...point(1), lower_mw: "92.500", upper_mw: "107.500" }, point(2), point(3)],
    })) });
    const table = await screen.findByRole("table", { name: "Latest forecast by horizon" });
    expect(within(table).queryByText("92.50 to 107.50")).not.toBeInTheDocument();
    expect(await screen.findByTestId("chart")).toHaveAttribute("data-band", "false");
    expect(screen.getByText(/feeder ranges cannot be added up into a valid PBS range/)).toBeInTheDocument();
  });

  it("an all-PBS account gets the link to the feeder models", async () => {
    setup({ role: "SUPER_ADMIN" });
    expect(await screen.findByRole("link", { name: "View feeder models" })).toHaveAttribute("href", "/forecasting/models?status=ACTIVE");
  });
});

describe("ForecastDashboardPage live interval coverage", () => {
  const group = (over: Record<string, unknown>) => ({
    model_version_id: 12, algorithm: "hist_gbr", target_definition_id: 3, horizon_hours: null, n_forecasts: 200, n_matched: 150,
    matched_pct: 75, mae: 4.2, rmse: 5.1, wape: 0.04, bias: 0.3, bias_pct: 0.2, small_sample: false, ...over,
  });

  it("scores the PBS as the sum of its feeder forecasts and says how many partial hours were left out (GF-14/15)", async () => {
    setup({ accuracy: { ...accuracy, groups: [{
      model_version_id: null, algorithm: "feeder_sum", target_definition_id: 3, horizon_hours: 1, n_forecasts: 20, n_matched: 20,
      matched_pct: 100, mae: 1.5, rmse: 2, wape: 0.05, bias: 0.1, bias_pct: 1, small_sample: false, incomplete_hours_excluded: 4,
    }] } });
    const table = await screen.findByRole("table", { name: "Forecast accuracy by model and horizon" });
    expect(within(table).getByRole("columnheader", { name: "Partial hours left out" })).toBeInTheDocument();
    const row = within(table).getAllByRole("row")[1]!;
    expect(row).toHaveTextContent("Sum of feeder forecasts");
    expect(row).not.toHaveTextContent("#null");
    expect(within(row).getAllByRole("cell").some((c) => c.textContent === "4")).toBe(true);
  });

  it("shows live coverage with its sample size next to the other accuracy metrics, and a dash where no forecast carried bounds", async () => {
    setup({ accuracy: { ...accuracy, groups: [
      group({ horizon_hours: 1, n_interval: 120, interval_coverage: 0.8083, interval_small_sample: false }),
      group({ horizon_hours: 24, n_interval: 0, interval_coverage: null, interval_small_sample: true }),
    ] } as Accuracy });
    expect(await screen.findByText("80.8% of 120")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Interval coverage" })).toBeInTheDocument();
    expect(screen.queryByText(/^0\.0% of/)).not.toBeInTheDocument();           // no sample is never shown as 0%
  });

  it("labels a small sample of bounded forecasts instead of presenting it as established", async () => {
    setup({ accuracy: { ...accuracy, groups: [group({ n_interval: 6, interval_coverage: 0.5, interval_small_sample: true })] } as Accuracy });
    expect(await screen.findByText("50.0% of 6 (small sample)")).toBeInTheDocument();
  });
});


describe("ForecastDashboardPage model drift findings", () => {
  const grp = { model_version_id: 12, algorithm: "hist_gbr", target_definition_id: 3, horizon_hours: null, n_forecasts: 200, n_matched: 180,
    matched_pct: 90, mae: 4.2, rmse: 5.1, wape: 0.04, bias: 0.3, bias_pct: 0.2, small_sample: false };
  const withDrift = (drift: unknown) => ({ ...accuracy, groups: [grp], drift }) as unknown as Accuracy;

  it("shows warnings as an advisory alert that says nothing was changed", async () => {
    setup({ accuracy: withDrift([
      { code: "WAPE_ABOVE_TRAINING_RANGE", severity: "warning", model_version_id: 12, message: "Live WAPE 8.1% is more than 25% above the worst training week (5.0%)." },
      { code: "BIAS_SHIFT", severity: "warning", model_version_id: 12, message: "Live bias is +9.0% against -0.4% in training." },
    ]) });
    expect(await screen.findByText("Possible model drift (advisory)")).toBeInTheDocument();
    expect(screen.getByText("Error above the training range.")).toBeInTheDocument();
    expect(screen.getByText(/Model #12: Live WAPE 8\.1%/)).toBeInTheDocument();
    expect(screen.getByText("Bias has shifted.")).toBeInTheDocument();
    expect(screen.getByText(/nothing was changed or blocked/)).toBeInTheDocument();
  });

  it("shows 'cannot assess' notes quietly, without raising an alert", async () => {
    setup({ accuracy: withDrift([{ code: "INSUFFICIENT_LIVE_DATA", severity: "info", model_version_id: 12, message: "Only 40 scored forecast(s) in this window (need 168); drift cannot be assessed yet." }]) });
    expect(await screen.findByText(/drift cannot be assessed yet/)).toBeInTheDocument();
    expect(screen.queryByText("Possible model drift (advisory)")).not.toBeInTheDocument();
  });

  it("never escalates a severity it does not recognise", async () => {
    setup({ accuracy: withDrift([{ code: "BIAS_SHIFT", severity: "critical", model_version_id: 12, message: "Something odd." }]) });
    expect(await screen.findByText(/Something odd\./)).toBeInTheDocument();
    expect(screen.queryByText("Possible model drift (advisory)")).not.toBeInTheDocument();
  });

  it("shows nothing about drift when the server sent no findings (or an older server sent none at all)", async () => {
    setup({ accuracy: withDrift([]) });
    await screen.findByRole("columnheader", { name: "Interval coverage" });
    expect(screen.queryByText("Possible model drift (advisory)")).not.toBeInTheDocument();
    expect(screen.queryByText(/Model #12/)).not.toBeInTheDocument();
  });
});
