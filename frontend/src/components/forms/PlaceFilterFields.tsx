import { useCurrentUser } from "../../hooks/useApi";
import { labelMap, useFeeders, useGrids, useZones } from "../../hooks/useLookups";
import { PbsSelect, usePbsList } from "../../hooks/usePbs";
import { showZoneFilter, withGrid, withZone, type Place } from "../../lib/place";
import { Select } from "../ui/Input";
import { Field } from "./Field";

export interface PlaceFilterFieldsProps {
  idPrefix: string;
  value: Place;
  onChange: (place: Place) => void;
}

/** Zone / PBS / Grid / Feeder filters (REP-2), shared by Entry review and Reports. Every list comes from the server already scoped
 *  to the account (a PBS account sees its own Zone, the Grids feeding its PBS and its feeders), and the server checks every id it
 *  is sent again, so a choice here can only narrow. Zone appears only when the account reads PBS in more than one Zone.
 *  Returns the fields without a wrapper row, so each page places them in its own filter layout. */
export function PlaceFilterFields({ idPrefix, value, onChange }: PlaceFilterFieldsProps) {
  const user = useCurrentUser();
  const pbs = usePbsList();
  const showZone = showZoneFilter(user?.scope, (pbs.data?.items ?? []).map((p) => p.zone_id));
  const zones = useZones(showZone);
  const grids = useGrids();
  const feeders = useFeeders();
  const gridCodes = labelMap(grids.data, (g) => g.code);
  const feederGrid = (id: number) => feeders.data?.find((f) => f.id === id)?.grid_id;
  const feederOptions = (feeders.data ?? []).filter((f) => value.gridId === null || f.grid_id === value.gridId);
  const id = (name: string) => `${idPrefix}-${name}`;
  const num = (raw: string) => (raw === "" ? null : Number(raw));

  return (
    <>
      {showZone && (
        <div className="w-56">
          <Field id={id("zone")} label="Zone">
            <Select id={id("zone")} value={value.zoneId ?? ""} disabled={zones.isPending}
              onChange={(e) => onChange(withZone(value, num(e.target.value)))}>
              <option value="">All zones</option>
              {(zones.data ?? []).map((z) => <option key={z.id} value={z.id}>{z.code} – {z.name}</option>)}
            </Select>
          </Field>
        </div>
      )}
      <div className="w-56">
        <Field id={id("pbs")} label="PBS">
          <PbsSelect id={id("pbs")} allowAll zoneId={value.zoneId} value={value.pbsId} onChange={(v) => onChange({ ...value, pbsId: v })} />
        </Field>
      </div>
      <div className="w-48">
        <Field id={id("grid")} label="Grid">
          <Select id={id("grid")} value={value.gridId ?? ""} disabled={grids.isPending}
            onChange={(e) => onChange(withGrid(value, num(e.target.value), feederGrid))}>
            <option value="">All grids</option>
            {(grids.data ?? []).map((g) => <option key={g.id} value={g.id}>{g.code} – {g.name}</option>)}
          </Select>
        </Field>
      </div>
      <div className="w-56">
        <Field id={id("feeder")} label="Feeder">
          <Select id={id("feeder")} value={value.feederId ?? ""} onChange={(e) => onChange({ ...value, feederId: num(e.target.value) })}>
            <option value="">All</option>
            {feederOptions.map((f) => <option key={f.id} value={f.id}>{`${gridCodes.get(f.grid_id) ?? "?"} / ${f.code}`}</option>)}
          </Select>
        </Field>
      </div>
    </>
  );
}
