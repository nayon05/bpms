import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/http";
import type { Grid, Page, Pbs, Zone } from "../../api/types";
import { makeUser } from "../../lib/testing";
import { fakeApi, renderWithProviders } from "../../test-utils";
import { MapPage } from "./MapPage";

const spies = vi.hoisted(() => ({ fitBounds: vi.fn() }));

// Leaflet cannot render in jsdom. The stubs record what would be drawn (and where), which is what these rules are about.
vi.mock("leaflet/dist/leaflet.css", () => ({}));
vi.mock("react-leaflet", async () => {
  const { createElement: h } = await import("react");
  type P = { children?: unknown; [k: string]: unknown };
  const bounds = { getSouth: () => 20, getWest: () => 88, getNorth: () => 27, getEast: () => 93 };
  const map = { fitBounds: spies.fitBounds, getBounds: () => bounds };
  return {
    MapContainer: ({ children }: P) => h("div", { "data-testid": "map" }, children as never),
    TileLayer: ({ url, attribution }: P) => h("div", { "data-testid": "tiles", "data-url": String(url), "data-attribution": String(attribution) }),
    CircleMarker: ({ children, center, radius }: P) => h("div", { "data-testid": "marker", "data-center": JSON.stringify(center), "data-radius": String(radius) }, children as never),
    Polygon: ({ children, pathOptions }: P) => h("div", { "data-testid": "area", "data-dashed": String(Boolean((pathOptions as { dashArray?: string }).dashArray)) }, children as never),
    Popup: ({ children }: P) => h("div", null, children as never),
    useMap: () => map,
    useMapEvents: () => map,
  };
});

const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 200, offset: 0 });
const pbs = (id: number, over: Partial<Pbs> = {}): Pbs => ({
  id, zone_id: 1, code: `P${id}`, name: `Pbs ${id}`, address_line: null, division: null, district: null, upazila: null, postal_code: null,
  contact_phone: null, contact_email: null, latitude: null, longitude: null, service_area: null, is_active: true, ...over,
});
const grid = (id: number, over: Partial<Grid> = {}): Grid => ({
  id, code: `G${id}`, name: `Grid ${id}`, address_line: null, division: null, district: null, upazila: null, elevation_m: null,
  latitude: null, longitude: null, site_boundary: null, is_active: true, ...over,
});
const sq = (lon: number, lat: number, d = 0.1) => [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]];
const zones: Zone[] = [{ id: 1, code: "Z1", name: "North Zone" }, { id: 2, code: "Z2", name: "South Zone" }] as unknown as Zone[];

function setup(p: Pbs[], g: Grid[], opts: { pbsList?: ReturnType<typeof vi.fn> } = {}) {
  const api = fakeApi({
    pbs: { list: opts.pbsList ?? vi.fn().mockResolvedValue(page(p)) },
    grids: { list: vi.fn().mockResolvedValue(page(g)) },
    zones: { list: vi.fn().mockResolvedValue(page(zones)) },
  });
  renderWithProviders(<MapPage />, { user: makeUser("SUPER_ADMIN"), api });
}

const data = () => ({
  pbs: [
    pbs(1, { zone_id: 1, latitude: 23.8, longitude: 90.4, district: "Gazipur", service_area: { type: "Polygon", coordinates: sq(90.3, 23.7) } }),
    pbs(2, { zone_id: 2, latitude: 24.9, longitude: 91.9, district: "Sylhet" }),
    pbs(3),                                                   // no location
    pbs(4, { latitude: 0, longitude: 0 }),                    // placeholder pair
  ],
  grids: [
    grid(1, { latitude: 23.9, longitude: 90.5, district: "Gazipur", site_boundary: { type: "Polygon", coordinates: sq(90.5, 23.9, 0.01) } }),
    grid(2),
  ],
});

describe("MapPage", () => {
  it("draws only recorded, valid locations and areas, and says plainly what could not be drawn", async () => {
    const d = data();
    setup(d.pbs, d.grids);
    expect(await screen.findByTestId("map")).toBeInTheDocument();
    expect(screen.getAllByTestId("marker")).toHaveLength(3);                 // PBS 1, PBS 2, Grid 1
    expect(screen.getAllByTestId("area")).toHaveLength(2);
    const warning = screen.getByText("Not everything can be drawn").closest("[role]") as HTMLElement;
    expect(within(warning).getByText("1 of 4 PBS has no location yet.")).toBeInTheDocument(); // PBS 3; PBS 4 (0, 0) is counted below
    expect(within(warning).getByText("1 of 2 Grids has no location yet.")).toBeInTheDocument();
    expect(within(warning).getByText(/exactly \(0, 0\)/)).toBeInTheDocument();
    expect(within(warning).getByText(/nothing is estimated/i)).toBeInTheDocument();
  });

  it("positions are passed to the map as [latitude, longitude]", async () => {
    const d = data();
    setup(d.pbs, d.grids);
    const centers = (await screen.findAllByTestId("marker")).map((m) => m.getAttribute("data-center"));
    expect(centers).toContain("[23.8,90.4]");
  });

  it("states that proximity is not electrical connectivity, and marks the grid boundary as a site boundary", async () => {
    const d = data();
    setup(d.pbs, d.grids);
    expect(await screen.findByText(/show electrical connectivity/)).toBeInTheDocument();
    expect(screen.getByText(/Grid site boundaries \(not coverage\)/)).toBeInTheDocument();
    const areas = screen.getAllByTestId("area");
    expect(areas.map((a) => a.getAttribute("data-dashed")).sort()).toEqual(["false", "true"]);     // PBS area solid, grid boundary dashed
  });

  it("uses the configured tile server and attribution", async () => {
    setup([], []);
    const tiles = await screen.findByTestId("tiles");
    expect(tiles.getAttribute("data-url")).toContain("{z}/{x}/{y}");
    expect(tiles.getAttribute("data-attribution")).toContain("OpenStreetMap");
  });

  it("with nothing recorded it says so instead of showing a misleading map", async () => {
    setup([pbs(1)], [grid(1)]);
    expect(await screen.findByText(/nothing to draw yet/i)).toBeInTheDocument();
    expect(screen.queryAllByTestId("marker")).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Fit to data" })).toBeDisabled();
  });

  it("the Zone filter narrows PBS only; Grids stay", async () => {
    const d = data();
    setup(d.pbs, d.grids);
    await screen.findByTestId("map");
    await within(screen.getByLabelText("Zone")).findByRole("option", { name: "South Zone" }); // zones load asynchronously
    await userEvent.selectOptions(screen.getByLabelText("Zone"), "2");
    const table = screen.getByRole("table", { name: "Located PBS and Grids" });
    expect(within(table).getByText("P2")).toBeInTheDocument();
    expect(within(table).queryByText("P1")).not.toBeInTheDocument();
    expect(within(table).getByText("G1")).toBeInTheDocument();
    expect(screen.getAllByTestId("area")).toHaveLength(1);                   // PBS 1's area is gone, the grid boundary remains
  });

  it("the text filter matches district case-insensitively and empties the table when nothing matches", async () => {
    const d = data();
    setup(d.pbs, d.grids);
    await screen.findByTestId("map");
    await userEvent.type(screen.getByLabelText("Name, code, district or upazila"), "  GAZIPUR ");
    const table = screen.getByRole("table", { name: "Located PBS and Grids" });
    expect(within(table).getByText("P1")).toBeInTheDocument();
    expect(within(table).getByText("G1")).toBeInTheDocument();
    expect(within(table).queryByText("P2")).not.toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Name, code, district or upazila"));
    await userEvent.type(screen.getByLabelText("Name, code, district or upazila"), "zzz");
    expect(screen.getByText("Nothing matches the current filters.")).toBeInTheDocument();
  });

  it("layer toggles hide a whole kind", async () => {
    const d = data();
    setup(d.pbs, d.grids);
    await screen.findByTestId("map");
    await userEvent.click(screen.getByLabelText("Grid sites"));
    expect(screen.getAllByTestId("marker")).toHaveLength(2);
  });

  it("the table beside the map lists the same located items, with Grids shown as having no Zone", async () => {
    const d = data();
    setup(d.pbs, d.grids);
    const table = await screen.findByRole("table", { name: "Located PBS and Grids" });
    expect(await within(table).findByText("North Zone")).toBeInTheDocument(); // zone names arrive after the first render
    expect(within(table).getByText("None (Grids have no Zone)")).toBeInTheDocument();
    expect(within(table).getByText("23.80000")).toBeInTheDocument();
  });

  it("fits the view to the data on load", async () => {
    const d = data();
    setup(d.pbs, d.grids);
    await screen.findByTestId("map");
    expect(spies.fitBounds).toHaveBeenCalled();
  });

  it("shows an error state when PBS cannot be loaded", async () => {
    setup([], [], { pbsList: vi.fn().mockRejectedValue(new ApiError(500, "internal_error", "boom", "req-1")) });
    expect(await screen.findByText("Something went wrong")).toBeInTheDocument();
    expect(screen.queryByTestId("map")).not.toBeInTheDocument();
  });
});
