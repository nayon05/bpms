import "leaflet/dist/leaflet.css";
import type { LatLngBoundsExpression, LatLngExpression } from "leaflet";
import { useEffect, useMemo, useState } from "react";
import { CircleMarker, MapContainer, Polygon, Popup, TileLayer, useMap, useMapEvents } from "react-leaflet";
import { Link } from "react-router-dom";
import type { Grid, Pbs } from "../../api/types";
import { MAP_ATTRIBUTION, MAP_TILE_URL } from "../../app/config/env";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { labelMap, useGrids, useAllPbs, useZones } from "../../hooks/useLookups";
import {
  ALL_LAYERS, applyFilters, buildMapLayers, DEFAULT_VIEW, fitBounds, locationNotices, type Bounds, type LayerToggles, type MapArea, type MapPoint,
} from "../../lib/map";

const DASH = "\u2014";
const toLeaflet = (b: Bounds): LatLngBoundsExpression => [[b.south, b.west], [b.north, b.east]];
const asPositions = (a: MapArea) => a.polygons as unknown as LatLngExpression[][][];   // readonly tuples -> Leaflet's mutable types

const LAYER_LABELS: { key: keyof LayerToggles; label: string }[] = [
  { key: "pbsPoints", label: "PBS offices" },
  { key: "pbsAreas", label: "PBS service areas" },
  { key: "gridPoints", label: "Grid sites" },
  { key: "gridBoundaries", label: "Grid site boundaries (not coverage)" },
];

/** Fits the view to the given bounds on mount and whenever `request` changes. */
function FitView({ bounds, request }: { bounds: Bounds | null; request: number }) {
  const map = useMap();
  useEffect(() => {
    if (bounds) map.fitBounds(toLeaflet(bounds), { padding: [24, 24], maxZoom: 12 });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-fit only on an explicit request, not on every filter keystroke
  }, [request]);
  return null;
}

/** Reports the visible bounds while "only what is in view" is on. */
function ViewTracker({ enabled, onChange }: { enabled: boolean; onChange: (b: Bounds | null) => void }) {
  const read = (m: ReturnType<typeof useMap>): Bounds => {
    const b = m.getBounds();
    return { south: b.getSouth(), west: b.getWest(), north: b.getNorth(), east: b.getEast() };
  };
  const map = useMapEvents({ moveend: () => { if (enabled) onChange(read(map)); } });
  useEffect(() => {
    onChange(enabled ? read(map) : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- run when the filter is toggled, not on every render
  }, [enabled]);
  return null;
}

function PointPopup({ p }: { p: MapPoint }) {
  return (
    <div className="text-sm">
      <p className="font-semibold">{p.name}</p>
      <p>{p.kind === "PBS" ? "PBS" : "Grid"} {p.code}{p.isActive ? "" : " (inactive)"}</p>
      <p>{[p.upazila, p.district, p.division].filter(Boolean).join(", ") || "No administrative area recorded"}</p>
      <Link className="text-blue-800 underline" to={p.kind === "PBS" ? "/admin/pbs" : "/admin/grids"}>Open {p.kind === "PBS" ? "PBS" : "Grids"} list</Link>
    </div>
  );
}

function MapView({ pbs, grids }: { pbs: readonly Pbs[]; grids: readonly Grid[] }) {
  const zones = useZones();
  const zoneNames = labelMap(zones.data, (z) => z.name);
  const layers = useMemo(() => buildMapLayers(pbs, grids), [pbs, grids]);
  const [zoneId, setZoneId] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [toggles, setToggles] = useState<LayerToggles>(ALL_LAYERS);
  const [onlyInView, setOnlyInView] = useState(false);
  const [viewBounds, setViewBounds] = useState<Bounds | null>(null);
  const [fitRequest, setFitRequest] = useState(0);

  const shown = useMemo(
    () => applyFilters(layers, { zoneId, text, bounds: onlyInView ? viewBounds : null, layers: toggles }),
    [layers, zoneId, text, onlyInView, viewBounds, toggles],
  );
  const initialFit = useMemo(() => fitBounds(layers.points, layers.areas), [layers]);
  const notices = locationNotices(layers.counts);
  const nothingDrawable = layers.points.length === 0 && layers.areas.length === 0;

  const columns = [
    col<MapPoint>("Type", (p) => (p.kind === "PBS" ? "PBS" : "Grid")),
    col<MapPoint>("Code", (p) => p.code),
    col<MapPoint>("Name", (p) => p.name),
    col<MapPoint>("Zone", (p) => (p.kind === "PBS" ? (p.zoneId !== null ? zoneNames.get(p.zoneId) ?? `Zone ${p.zoneId}` : DASH) : "None (Grids have no Zone)")),
    col<MapPoint>("District", (p) => p.district ?? DASH),
    col<MapPoint>("Upazila", (p) => p.upazila ?? DASH),
    col<MapPoint>("Latitude", (p) => p.position[0].toFixed(5)),
    col<MapPoint>("Longitude", (p) => p.position[1].toFixed(5)),
    col<MapPoint>("Status", (p) => (p.isActive ? "Active" : "Inactive")),
  ];

  return (
    <div className="space-y-3">
      <Alert kind="info">
        Positions show where an office or site is. They do <strong>not</strong> show electrical connectivity: which feeders serve which PBS comes
        from the effective-dated assignments, never from how close two points are.
      </Alert>
      {notices.length > 0 && (
        <Alert kind="warning" title="Not everything can be drawn">
          <ul className="list-disc pl-5">{notices.map((n) => <li key={n}>{n}</li>)}</ul>
          <p className="mt-1 text-xs">Locations and areas are shown only when they are recorded and valid; nothing is estimated.</p>
        </Alert>
      )}
      {nothingDrawable && <Alert kind="info">There is nothing to draw yet: no PBS or Grid has a usable location or area.</Alert>}

      <div className="flex flex-wrap items-end gap-3">
        <Field id="map-zone" label="Zone" hint="Applies to PBS only; Grids belong to no Zone.">
          <Select id="map-zone" value={zoneId === null ? "" : String(zoneId)} onChange={(e) => setZoneId(e.target.value === "" ? null : Number(e.target.value))}>
            <option value="">All Zones</option>
            {(zones.data ?? []).map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
          </Select>
        </Field>
        <Field id="map-text" label="Name, code, district or upazila">
          <Input id="map-text" value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={onlyInView} onChange={(e) => setOnlyInView(e.target.checked)} />
          Only what is in the current map view
        </label>
        <Button variant="secondary" onClick={() => setFitRequest((n) => n + 1)} disabled={initialFit === null}>Fit to data</Button>
      </div>
      <fieldset className="flex flex-wrap gap-4 text-sm">
        <legend className="mb-1 font-medium">Layers</legend>
        {LAYER_LABELS.map((l) => (
          <label key={l.key} className="flex items-center gap-2">
            <input type="checkbox" checked={toggles[l.key]} onChange={(e) => setToggles((t) => ({ ...t, [l.key]: e.target.checked }))} />
            {l.label}
          </label>
        ))}
      </fieldset>

      <div role="region" aria-label="Map of PBS and Grid locations" className="h-[28rem] overflow-hidden rounded border border-slate-300">
        <MapContainer center={DEFAULT_VIEW.center as unknown as LatLngExpression} zoom={DEFAULT_VIEW.zoom} className="h-full w-full" scrollWheelZoom>
          <TileLayer url={MAP_TILE_URL} attribution={MAP_ATTRIBUTION} />
          <FitView bounds={initialFit} request={fitRequest} />
          <ViewTracker enabled={onlyInView} onChange={setViewBounds} />
          {shown.areas.map((a) => (
            <Polygon
              key={`${a.kind}-${a.id}`}
              positions={asPositions(a)}
              pathOptions={a.kind === "PBS_SERVICE_AREA"
                ? { color: "#1d4ed8", weight: 2, fillOpacity: 0.08 }
                : { color: "#b45309", weight: 2, dashArray: "6 4", fillOpacity: 0.15 }}
            >
              <Popup>
                <p className="text-sm font-semibold">{a.name}</p>
                <p className="text-sm">{a.kind === "PBS_SERVICE_AREA" ? "PBS service area" : "Grid site boundary (the site itself, not an electrical coverage area)"}</p>
              </Popup>
            </Polygon>
          ))}
          {shown.points.map((p) => (
            <CircleMarker
              key={`${p.kind}-${p.id}`}
              center={p.position as unknown as LatLngExpression}
              radius={p.kind === "PBS" ? 9 : 6}
              pathOptions={p.kind === "PBS"
                ? { color: "#1e3a8a", fillColor: "#3b82f6", fillOpacity: p.isActive ? 0.85 : 0.25, weight: 2 }
                : { color: "#92400e", fillColor: "#f59e0b", fillOpacity: p.isActive ? 0.85 : 0.25, weight: 2, dashArray: "2 3" }}
            >
              <Popup><PointPopup p={p} /></Popup>
            </CircleMarker>
          ))}
        </MapContainer>
      </div>
      <p className="text-xs text-slate-600">
        Legend: large solid blue circle = PBS office; small dashed orange circle = Grid site; blue outline = PBS service area; dashed orange outline = Grid site boundary.
        Tiles come from the configured tile server.
      </p>

      <section aria-labelledby="map-table-heading">
        <h2 id="map-table-heading" className="mb-1 text-lg font-semibold">Located PBS and Grids ({shown.points.length})</h2>
        {shown.points.length === 0
          ? <p className="text-sm text-slate-600">Nothing matches the current filters.</p>
          : <DataTable data={shown.points} columns={columns} caption="Located PBS and Grids" />}
      </section>
    </div>
  );
}

export function MapPage() {
  const pbs = useAllPbs();
  const grids = useGrids();
  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Map</h1>
      <QueryState query={pbs}>
        {(p) => (
          <QueryState query={grids}>
            {(g) => <MapView pbs={p} grids={g} />}
          </QueryState>
        )}
      </QueryState>
    </div>
  );
}
