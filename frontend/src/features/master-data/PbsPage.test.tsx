import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Pbs, Zone } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { PbsPage } from "./PbsPage";

const ZONES: Zone[] = [{ id: 1, code: "ZN", name: "North" }, { id: 2, code: "ZS", name: "South" }];
const pbs = (id: number, zone_id: number, code: string, name: string, district: string | null, is_active = true): Pbs => ({
  id, zone_id, code, name, district, is_active, address_line: null, division: null, upazila: null, postal_code: null,
  contact_phone: null, contact_email: null, latitude: null, longitude: null, service_area: null,
});
const ALL = [
  pbs(1, 1, "DHK-1", "Dhaka PBS 1", "Dhaka"), pbs(2, 1, "DHK-2", "Dhaka PBS 2", "Dhaka", false),
  pbs(3, 2, "CTG-1", "Chattogram PBS 1", "Chattogram"),
];
type Q = { q?: string; offset?: number; zone_id?: string; is_active?: string };

/** A fake server applying q (code/name/district), zone_id and is_active like the API. */
function setup(role: Parameters<typeof makeUser>[0] = "SUPER_ADMIN", route = "/") {
  const list = vi.fn((q: Q) => {
    const t = (q.q ?? "").toLowerCase();
    const items = ALL.filter((p) => [p.code, p.name, p.district ?? ""].some((v) => v.toLowerCase().includes(t)))
      .filter((p) => q.zone_id === undefined || String(p.zone_id) === q.zone_id)
      .filter((p) => q.is_active === undefined || String(p.is_active) === q.is_active);
    return Promise.resolve({ items, total: items.length, limit: 25, offset: q.offset ?? 0 });
  });
  const zones = vi.fn().mockResolvedValue({ items: ZONES, total: ZONES.length, limit: 200, offset: 0 });
  renderWithProviders(<PbsPage />, { user: makeUser(role), api: fakeApi({ pbs: { list }, zones: { list: zones } }), route });
  return {
    list,
    box: () => screen.getByLabelText("Search code, name or district"),
    zone: () => screen.getByLabelText("Zone"),
    status: () => screen.getByLabelText("Status"),
  };
}
const filterCalls = (list: ReturnType<typeof setup>["list"]) => list.mock.calls.map(([q]) => q);

describe("PbsPage search and filters", () => {
  it("Status filter sends is_active and shows only inactive PBS, in one request", async () => {
    const { list, status } = setup();
    await screen.findByText("Dhaka PBS 1");
    const before = list.mock.calls.length;
    await userEvent.selectOptions(status(), "Inactive");
    await waitFor(() => expect(screen.queryByText("Dhaka PBS 1")).not.toBeInTheDocument());
    expect(screen.getByText("Dhaka PBS 2")).toBeInTheDocument();
    expect(list.mock.calls.slice(before).map(([q]) => q.is_active)).toEqual(["false"]);
  });

  it("Zone filter lists the authorized zones and sends zone_id", async () => {
    const { list, zone } = setup();
    await screen.findByText("Dhaka PBS 1");
    await waitFor(() => expect(screen.getByRole("option", { name: "ZS – South" })).toBeInTheDocument());
    await userEvent.selectOptions(zone(), "ZS – South");
    await waitFor(() => expect(screen.queryByText("Dhaka PBS 1")).not.toBeInTheDocument());
    expect(screen.getByText("Chattogram PBS 1")).toBeInTheDocument();
    expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ zone_id: "2" }));
  });

  it("search + Zone + Status combine; All clears one filter; Reset filters clears everything", async () => {
    const { list, box, zone, status } = setup();
    await screen.findByText("Dhaka PBS 1");
    await waitFor(() => expect(screen.getByRole("option", { name: "ZN – North" })).toBeInTheDocument());
    await userEvent.selectOptions(zone(), "ZN – North");
    await userEvent.selectOptions(status(), "Active");
    await userEvent.type(box(), "dhaka");
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ q: "dhaka", zone_id: "1", is_active: "true" })));
    expect(await screen.findByText("Dhaka PBS 1")).toBeInTheDocument();
    expect(screen.queryByText("Dhaka PBS 2")).not.toBeInTheDocument();

    await userEvent.selectOptions(status(), "All");                     // clears only Status
    await waitFor(() => expect(screen.getByText("Dhaka PBS 2")).toBeInTheDocument());
    const last = filterCalls(list).at(-1)!;
    expect(last).toEqual(expect.objectContaining({ q: "dhaka", zone_id: "1" }));
    expect(last).not.toHaveProperty("is_active");

    await userEvent.click(screen.getByRole("button", { name: "Reset filters" }));
    await waitFor(() => expect(screen.getByText("Chattogram PBS 1")).toBeInTheDocument());
    expect(box()).toHaveValue("");
    expect(zone()).toHaveValue("");
    expect(status()).toHaveValue("");
    const reset = filterCalls(list).at(-1)!;
    expect(reset).not.toHaveProperty("q");
    expect(reset).not.toHaveProperty("zone_id");
    expect(reset).not.toHaveProperty("is_active");
    expect(screen.queryByRole("button", { name: "Reset filters" })).not.toBeInTheDocument();
  });

  it("no match with filters shows the message and Reset filters", async () => {
    const { box, zone } = setup();
    await screen.findByText("Dhaka PBS 1");
    await waitFor(() => expect(screen.getByRole("option", { name: "ZS – South" })).toBeInTheDocument());
    await userEvent.selectOptions(zone(), "ZS – South");
    await userEvent.type(box(), "dhaka");
    expect(await screen.findByText("No PBS records match the current search and filters.")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Reset filters" }).at(-1)!);
    expect(await screen.findByText("Dhaka PBS 1")).toBeInTheDocument();
  });

  it("a filter change starts at page 1 and never sends the old offset with the new filter", async () => {
    const { list, status } = setup("SUPER_ADMIN", "/?offset=25");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ offset: 25 })));
    await userEvent.selectOptions(status(), "Active");
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ is_active: "true", offset: 0 })));
    expect(filterCalls(list).some((q) => q.is_active === "true" && q.offset !== 0)).toBe(false);
  });

  it("read-only users can search and filter, and get no actions", async () => {
    const { list, box, status } = setup("PBS_REPORT_VIEWER");
    await screen.findByText("Dhaka PBS 1");
    expect(screen.queryByRole("button", { name: /add pbs/i })).not.toBeInTheDocument();
    await userEvent.selectOptions(status(), "Active");
    await userEvent.type(box(), "ctg");
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ q: "ctg", is_active: "true" })));
    expect(await screen.findByText("Chattogram PBS 1")).toBeInTheDocument();
  });
});
