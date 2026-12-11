import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { AggHour, BrebForecast, Page, TargetDefinition } from "../../api/types";
import type { CurrentUser } from "../../lib/permissions";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { BrebForecastPage } from "./BrebForecastPage";

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 200, offset: 0 });
const target = { id: 7, name: "official-demand", version: 1, status: "APPROVED" } as TargetDefinition;
const rebAdmin: CurrentUser = { ...makeUser("REB_ADMIN", null), scope: "ALL" };
const zone = (code: string, status: "COMPLETE" | "PARTIAL" | "MISSING", mw: string | null) => ({
  kind: "ZONE" as const, id: code === "ZN" ? 1 : 2, code, status, forecast_mw: mw, available_feeder_count: mw === null ? 0 : 1, total_feeder_count: 2,
});
const hour = (local: number, over: Partial<AggHour> = {}): AggHour => ({
  hour_start_at: new Date(Date.UTC(2026, 0, 9, 18 + local)).toISOString(), local_hour: local, status: "MISSING", forecast_mw: null,
  available_feeder_count: 0, total_feeder_count: 4, missing_feeders: [], sources: [], excluded_unassigned: [],
  breakdown: [zone("ZN", "MISSING", null), zone("ZS", "MISSING", null)], ...over,
});
const forecast = (hours: AggHour[]): BrebForecast => ({
  forecast_date: "2026-01-10", timezone: "Asia/Dhaka", target: { id: 7, name: "official-demand", version: 1, status: "APPROVED" },
  horizon_hours: 1, unit: "MW", zones: [{ id: 1, code: "ZN", name: "North" }, { id: 2, code: "ZS", name: "South" }], hours,
  summary: { complete_hours: hours.filter((h) => h.status === "COMPLETE").length, partial_hours: hours.filter((h) => h.status === "PARTIAL").length, missing_hours: hours.filter((h) => h.status === "MISSING").length },
  generated_at: "2026-01-09T18:00:00Z", notes: ["BREB forecast = sum of all PBS forecasts."],
});

function setup(user: CurrentUser = rebAdmin) {
  const breb = vi.fn().mockResolvedValue(forecast(Array.from({ length: 24 }, (_, i) =>
    i === 9 ? hour(9, { status: "COMPLETE", forecast_mw: "1111.000", available_feeder_count: 4, breakdown: [zone("ZN", "COMPLETE", "1001.000"), zone("ZS", "COMPLETE", "110.000")] }) : hour(i))));
  const api = fakeApi({ forecasting: { breb, targets: { list: vi.fn().mockResolvedValue(page([target])) } } });
  renderWithProviders(<BrebForecastPage />, { user, api, route: "/forecasting/breb?date=2026-01-10" });
  return { breb };
}

describe("BrebForecastPage", () => {
  it("asks for the approved target, the date and lead time 1, and shows each Zone's own status", async () => {
    const { breb } = setup();
    const rows = within(await screen.findByRole("table")).getAllByRole("row");
    expect(breb).toHaveBeenCalledWith({ forecast_date: "2026-01-10", target_definition_id: 7, horizon: 1 });
    const nine = rows.find((r) => r.textContent?.includes("09:00–10:00"))!;
    expect(nine).toHaveTextContent("1,111.000");
    expect(nine).toHaveTextContent("BREB total");
    expect(nine).toHaveTextContent("ZN Complete 1001.000, ZS Complete 110.000");
    const ten = rows.find((r) => r.textContent?.includes("10:00–11:00"))!;
    expect(ten).toHaveTextContent("No forecast");
  });

  it("asks nothing of the server for an account without an all-PBS scope (GF-12)", async () => {
    const viewer: CurrentUser = { ...makeUser("REB_REPORT_VIEWER", null), scope: "GRANTED" };
    const { breb } = setup(viewer);
    expect(await screen.findByText(/available only to accounts that can see every PBS/)).toBeInTheDocument();
    expect(breb).not.toHaveBeenCalled();
  });
});
