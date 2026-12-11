import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { AggMissingFeeder, GridFeeder, GridForecast, GridForecastHour, GridRef, Page, TargetDefinition } from "../../api/types";
import type { CurrentUser } from "../../lib/permissions";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { GridForecastPage } from "./GridForecastPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 200, offset: 0 });
const grids: GridRef[] = [{ id: 3, code: "G", name: "Grid G", is_active: true }];
const target = { id: 7, name: "official-demand", version: 1, status: "APPROVED" } as TargetDefinition;
const feeders: GridFeeder[] = [1, 2, 3].map((i) => ({ id: i, code: `F-${i}`, name: `F${i}`, is_active: true, grid_id: 3 }));
const OFF: GridFeeder = { id: 4, code: "F-OFF", name: "Off", is_active: false, grid_id: 3 };
const missingOf = (f: GridFeeder): AggMissingFeeder => ({ feeder_id: f.id, feeder_code: f.code, pbs_id: 1, pbs_code: "P", is_active: f.is_active });
const rebOperator: CurrentUser = { ...makeUser("REB_OPERATOR", null), scope: "ALL" };

function hour(local: number, over: Partial<GridForecastHour> = {}): GridForecastHour {
  return {
    hour_start_at: new Date(Date.UTC(2026, 0, 9, 18 + local)).toISOString(), local_hour: local, status: "MISSING", forecast_mw: null,
    available_feeder_count: 0, total_feeder_count: 3, missing_feeders: feeders.map(missingOf), sources: [], excluded_unassigned: [], breakdown: [],
    ...over,
  };
}

function forecast(hours: GridForecastHour[], over: Partial<GridForecast> = {}): GridForecast {
  const n = (s: string) => hours.filter((h) => h.status === s).length;
  return {
    grid_id: 3, grid_code: "G", grid_name: "Grid G", grid_is_active: true, forecast_date: "2026-01-10", timezone: "Asia/Dhaka",
    target: { id: 7, name: "official-demand", version: 1, status: "APPROVED" }, horizon_hours: 1, unit: "MW",
    feeders: [...feeders, OFF], hours,
    summary: { complete_hours: n("COMPLETE"), partial_hours: n("PARTIAL"), missing_hours: n("MISSING") },
    generated_at: "2026-01-09T18:00:00Z", notes: ["PARTIAL: ... NOT a Grid total."], ...over,
  };
}

const src = (code: string, mw: string) => ({
  forecast_id: 1, feeder_id: 1, feeder_code: code, grid_id: 3, pbs_id: 1, pbs_code: "P", predicted_mw: mw, model_version_id: 5, horizon_hours: 1,
  forecast_origin: "2026-01-09T17:00:00Z", generated_at: "2026-01-09T18:00:00Z", data_quality_status: "OK",
});
const day = () => Array.from({ length: 24 }, (_, i) => {
  if (i === 9) return hour(9, { status: "COMPLETE", forecast_mw: "109.375", available_feeder_count: 3, missing_feeders: [], sources: [src("F-1", "40.125"), src("F-2", "60.250"), src("F-3", "9.000")] });
  if (i === 12) return hour(12, { excluded_unassigned: [{ forecast_id: 9, feeder_id: 8, feeder_code: "F-NEW", predicted_mw: "500.000", model_version_id: 6, reason: "NO_PBS_ASSIGNMENT" }] });
  if (i === 10) return hour(10, { status: "PARTIAL", forecast_mw: "50.000", available_feeder_count: 2, missing_feeders: [missingOf(feeders[1]!)], sources: [src("F-1", "40.000"), src("F-3", "10.000")] });
  return hour(i);
});

function setup(result: GridForecast | Error, user: CurrentUser = rebOperator) {
  const gridForecast = result instanceof Error ? vi.fn().mockRejectedValue(result) : vi.fn().mockResolvedValue(result);
  const gridList = vi.fn().mockResolvedValue(page(grids));
  const api = fakeApi({
    forecasting: { grids: gridList, gridForecast, targets: { list: vi.fn().mockResolvedValue(page([target])) } },
  });
  renderWithProviders(<GridForecastPage />, { user, api, route: "/forecasting/grids?date=2026-01-10" });
  return { gridForecast, gridList };
}

describe("GridForecastPage", () => {
  it("asks for the first Grid, the approved target, the date and lead time 1", async () => {
    const { gridForecast } = setup(forecast(day()));
    await screen.findByRole("table");
    expect(gridForecast).toHaveBeenCalledWith(3, { forecast_date: "2026-01-10", target_definition_id: 7, horizon: 1 });
  });

  it("shows complete, partial and missing hours with feeder values; a partial value is never a Grid total", async () => {
    setup(forecast(day()));
    const rows = within(await screen.findByRole("table")).getAllByRole("row");
    const complete = rows.find((r) => r.textContent?.includes("09:00–10:00"))!;
    expect(complete).toHaveTextContent("Complete");
    expect(complete).toHaveTextContent("109.375");
    expect(complete).toHaveTextContent("Grid total");
    expect(complete).toHaveTextContent("F-2 (P) 60.250");
    const partial = rows.find((r) => r.textContent?.includes("10:00–11:00"))!;
    expect(partial).toHaveTextContent("Partial: 2 of 3 feeders, not a Grid total");
    expect(partial).toHaveTextContent("F-2 (P)");
    const missing = rows.find((r) => r.textContent?.includes("11:00–12:00"))!;
    expect(missing).toHaveTextContent("No forecast");
    expect(missing).not.toHaveTextContent(/0\.000/);
    expect(screen.getByText("Some hours are partial")).toBeInTheDocument();
    expect(screen.getByText(/F-OFF \(inactive\)/)).toBeInTheDocument();
    expect(screen.getByText(/never add Grid totals to PBS totals/)).toBeInTheDocument();
  });

  it("GF-9a: an unassigned feeder's forecast is listed as left out, never summed", async () => {
    setup(forecast(day()));
    const rows = within(await screen.findByRole("table")).getAllByRole("row");
    const noon = rows.find((r) => r.textContent?.includes("12:00–13:00"))!;
    expect(noon).toHaveTextContent("No forecast");
    expect(noon).not.toHaveTextContent("500");
    expect(screen.getByText("Forecasts of unassigned feeders were left out")).toBeInTheDocument();
    expect(screen.getByText(/12:00–13:00: F-NEW 500\.000/)).toBeInTheDocument();
  });

  it("has no daily view (GF-4)", async () => {
    setup(forecast(day()));
    await screen.findByRole("table");
    expect(screen.queryByRole("tab", { name: /daily/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/daily/i)).toBeNull();
  });

  it("says plainly when no feeder has a forecast (never zero)", async () => {
    setup(forecast(Array.from({ length: 24 }, (_, i) => hour(i)), { generated_at: null }));
    expect(await screen.findByText(/No feeder of this Grid has a forecast/)).toBeInTheDocument();
  });

  it("shows the server's 404 (a Grid the caller may not read does not exist for it)", async () => {
    setup(new ApiError(404, "not_found", "Grid not found"));
    expect(await screen.findByText("Grid not found")).toBeInTheDocument();
  });

  it("asks nothing of the server for an account without an all-PBS scope (GF-8)", async () => {
    const viewer: CurrentUser = { ...makeUser("REB_REPORT_VIEWER", null), scope: "GRANTED" };
    const { gridForecast, gridList } = setup(forecast(day()), viewer);
    expect(await screen.findByText(/available only to accounts that can see every PBS/)).toBeInTheDocument();
    expect(gridList).not.toHaveBeenCalled();
    expect(gridForecast).not.toHaveBeenCalled();
  });
});
