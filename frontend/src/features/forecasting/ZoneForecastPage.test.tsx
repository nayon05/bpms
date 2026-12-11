import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Page, TargetDefinition, ZoneForecast, ZoneForecastHour, ZoneRef } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { ZoneForecastPage } from "./ZoneForecastPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 200, offset: 0 });
const zones: ZoneRef[] = [{ id: 3, code: "Z", name: "Zone Z" }, { id: 4, code: "Y", name: "Zone Y" }];
const target = { id: 7, name: "official-demand", version: 1, status: "APPROVED" } as TargetDefinition;
const pbs = [1, 2, 3].map((i) => ({ id: i, code: `PBS-${i}`, name: `P${i}`, is_active: true }));
// one feeder per PBS (F-1 serves PBS-1, ...): the Zone is computed from feeder forecasts (GF revision 2)
const missing = (i: number) => ({ feeder_id: i, feeder_code: `F-${i}`, pbs_id: i, pbs_code: `PBS-${i}`, is_active: true });
const group = (i: number, status: "COMPLETE" | "PARTIAL" | "MISSING", mw: string | null) => ({
  kind: "PBS" as const, id: i, code: `PBS-${i}`, status, forecast_mw: mw, available_feeder_count: mw === null ? 0 : 1, total_feeder_count: 1,
});

function hour(local: number, over: Partial<ZoneForecastHour> = {}): ZoneForecastHour {
  return {
    hour_start_at: new Date(Date.UTC(2026, 0, 9, 18 + local)).toISOString(), local_hour: local, status: "MISSING", forecast_mw: null,
    available_feeder_count: 0, total_feeder_count: 3, missing_feeders: [1, 2, 3].map(missing), sources: [], excluded_unassigned: [],
    breakdown: [group(1, "MISSING", null), group(2, "MISSING", null), group(3, "MISSING", null)], ...over,
  };
}

function forecast(hours: ZoneForecastHour[], over: Partial<ZoneForecast> = {}): ZoneForecast {
  const n = (s: string) => hours.filter((h) => h.status === s).length;
  return {
    zone_id: 3, zone_code: "Z", zone_name: "Zone Z", forecast_date: "2026-01-10", timezone: "Asia/Dhaka",
    target: { id: 7, name: "official-demand", version: 1, status: "APPROVED" }, horizon_hours: 1, unit: "MW", pbs, hours,
    summary: { complete_hours: n("COMPLETE"), partial_hours: n("PARTIAL"), missing_hours: n("MISSING") },
    daily: { available: false, reason: "Daily Zone forecast is not available: (decision U-6, MW-only)." },
    generated_at: "2026-01-09T18:00:00Z", notes: ["PARTIAL: ... NOT a Zone total."], ...over,
  };
}

const day = () => Array.from({ length: 24 }, (_, i) => {
  if (i === 9) return hour(9, { status: "COMPLETE", forecast_mw: "259.375", available_feeder_count: 3, missing_feeders: [] });
  if (i === 10) {
    return hour(10, {
      status: "PARTIAL", forecast_mw: "250.000", available_feeder_count: 2, missing_feeders: [missing(3)],
      breakdown: [group(1, "COMPLETE", "100.000"), group(2, "COMPLETE", "150.000"), group(3, "MISSING", null)],
    });
  }
  return hour(i);
});

function setup(result: ZoneForecast | Error, zoneItems = zones, route = "/forecasting/zones?date=2026-01-10") {
  const zoneForecast = result instanceof Error ? vi.fn().mockRejectedValue(result) : vi.fn().mockResolvedValue(result);
  const api = fakeApi({
    forecasting: {
      zones: vi.fn().mockResolvedValue(page(zoneItems)),
      zoneForecast,
      targets: { list: vi.fn().mockResolvedValue(page([target])) },
    },
  });
  renderWithProviders(<ZoneForecastPage />, { user: makeUser("REB_OPERATOR"), api, route });
  return { zoneForecast };
}

describe("ZoneForecastPage", () => {
  it("asks for the first allowed Zone, the approved target, the date and lead time 1", async () => {
    const { zoneForecast } = setup(forecast(day()));
    await screen.findByRole("table");
    expect(zoneForecast).toHaveBeenCalledWith(3, { forecast_date: "2026-01-10", target_definition_id: 7, horizon: 1 });
  });

  it("shows complete, partial and missing hours; a partial value is never called a Zone total", async () => {
    setup(forecast(day()));
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row");
    const complete = rows.find((r) => r.textContent?.includes("09:00–10:00"))!;
    expect(complete).toHaveTextContent("Complete");
    expect(complete).toHaveTextContent("259.375");
    expect(complete).toHaveTextContent("Zone total");
    expect(complete).toHaveTextContent("3 of 3");
    const partial = rows.find((r) => r.textContent?.includes("10:00–11:00"))!;
    expect(partial).toHaveTextContent("Partial");
    expect(partial).toHaveTextContent("250.000");
    expect(partial).toHaveTextContent("Partial: 2 of 3 feeders, not a Zone total");
    expect(partial).toHaveTextContent("F-3 (PBS-3)");
    // each PBS's own status, adding up to the Zone value
    expect(partial).toHaveTextContent("PBS-1 Complete 100.000, PBS-2 Complete 150.000, PBS-3 Missing");
    const missing = rows.find((r) => r.textContent?.includes("11:00–12:00"))!;
    expect(missing).toHaveTextContent("Missing");
    expect(missing).toHaveTextContent("No forecast");
    expect(missing).not.toHaveTextContent(/0\.000/);
    expect(screen.getByText("Some hours are partial")).toBeInTheDocument();
  });

  it("says plainly when no PBS has a forecast (never zero)", async () => {
    setup(forecast(Array.from({ length: 24 }, (_, i) => hour(i)), { generated_at: null }));
    expect(await screen.findByText(/Missing forecasts are never shown as zero/)).toBeInTheDocument();
  });

  it("explains an empty Zone", async () => {
    setup(forecast(Array.from({ length: 24 }, (_, i) => hour(i, { total_feeder_count: 0, missing_feeders: [], breakdown: [] })), { pbs: [], generated_at: null }));
    expect(await screen.findByText("This Zone has no PBS, so there is no Zone forecast.")).toBeInTheDocument();
  });

  it("the daily view says why it is not available", async () => {
    setup(forecast(day()));
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("tab", { name: "Daily" }));
    expect(await screen.findByText("Daily Zone forecast is not available")).toBeInTheDocument();
    expect(screen.getByText(/U-6/)).toBeInTheDocument();
  });

  it("explains when no Zone is available to the account", async () => {
    const { zoneForecast } = setup(forecast(day()), []);
    expect(await screen.findByText(/No Zone is available to you/)).toBeInTheDocument();
    expect(zoneForecast).not.toHaveBeenCalled();
  });

  it("changing the lead time asks the server again", async () => {
    const { zoneForecast } = setup(forecast(day()));
    await screen.findByRole("table");
    await userEvent.selectOptions(screen.getByLabelText("Lead time"), "24");
    expect(zoneForecast).toHaveBeenLastCalledWith(3, { forecast_date: "2026-01-10", target_definition_id: 7, horizon: 24 });
  });
});
