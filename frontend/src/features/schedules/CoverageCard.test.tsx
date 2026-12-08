import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ScheduleCoverage } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { CoverageCard } from "./CoverageCard";

const cov = (kind: "OPERATIONAL" | "TOU", o: Partial<ScheduleCoverage> = {}): ScheduleCoverage => ({
  kind, as_of: "2026-12-04", pbs_total: 4, covered_total: 2, unscheduled_total: 2, limit: 50, offset: 0,
  items: [
    { pbs_id: 1, code: "P1", name: "Alpha PBS", status: "NEVER_ASSIGNED", next_start: null, last_end: null },
    { pbs_id: 2, code: "P2", name: "Beta PBS", status: "GAP", next_start: "2027-01-01", last_end: "2026-03-31" },
  ], ...o,
});

function setup(byKind: Record<string, ScheduleCoverage>) {
  const coverage = vi.fn().mockImplementation(({ kind }: { kind: string }) => Promise.resolve(byKind[kind]));
  renderWithProviders(<CoverageCard />, { user: makeUser("SUPER_ADMIN"), api: fakeApi({ schedules: { coverage } }) });
  return { coverage };
}

describe("CoverageCard", () => {
  it("lists the PBS without a schedule, with the reason, for each kind separately", async () => {
    const { coverage } = setup({ OPERATIONAL: cov("OPERATIONAL"), TOU: cov("TOU", { unscheduled_total: 0, covered_total: 4, items: [] }) });
    expect(await screen.findByText("2 of 4 PBS have no operational schedule on 2026-12-04.")).toBeInTheDocument();
    expect(await screen.findByText("All 4 PBS have a TOU schedule on 2026-12-04.")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "PBS without a schedule: Operational schedule" });
    expect(within(table).getByText("Alpha PBS")).toBeInTheDocument();
    expect(within(table).getByText("No schedule ever assigned")).toBeInTheDocument();
    expect(within(table).getByText(/none is applied automatically/i)).toBeInTheDocument();
    expect(within(table).getByText("Previous schedule ended 2026-03-31; the next starts 2027-01-01.")).toBeInTheDocument();
    expect(coverage).toHaveBeenCalledWith({ kind: "OPERATIONAL", limit: 50 });
    expect(coverage).toHaveBeenCalledWith({ kind: "TOU", limit: 50 });
  });

  it("says when the list is cut and offers no assign or default control (it only reads)", async () => {
    setup({ OPERATIONAL: cov("OPERATIONAL", { unscheduled_total: 90 }), TOU: cov("TOU", { unscheduled_total: 0, items: [] }) });
    expect(await screen.findByText(/showing the first 2 of 90/i)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows the server's failure instead of an empty list", async () => {
    const coverage = vi.fn().mockRejectedValue(Object.assign(new Error("boom"), { status: 500, message: "Something went wrong" }));
    renderWithProviders(<CoverageCard />, { user: makeUser("SUPER_ADMIN"), api: fakeApi({ schedules: { coverage } }) });
    expect((await screen.findAllByRole("alert")).length).toBeGreaterThan(0);
  });
});
