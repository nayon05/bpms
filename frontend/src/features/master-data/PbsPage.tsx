import type { UseFormReturn } from "react-hook-form";
import { z } from "zod";
import type { Pbs } from "../../api/types";
import { col } from "../../components/tables/DataTable";
import { Badge } from "../../components/ui/Badge";
import { labelMap, useZones } from "../../hooks/useLookups";
import { parseGeoJsonPolygon, validateLatLon } from "../../lib/geo";
import { PERM } from "../../lib/permissions";
import { CrudPage, type CrudConfig, type CrudFilter } from "./CrudPage";
import { CheckboxField, SelectField, TextAreaField, TextField, emptyToNull } from "./fields";

const schema = z.object({
  zone_id: z.string().min(1, "Choose a zone"),
  code: z.string().trim().min(1, "Required").max(32, "At most 32 characters"),
  name: z.string().trim().min(1, "Required").max(200, "At most 200 characters"),
  address_line: z.string().max(500), division: z.string().max(100), district: z.string().max(100), upazila: z.string().max(100),
  postal_code: z.string().max(20), contact_phone: z.string().max(50),
  contact_email: z.string().max(255).refine((s) => s.trim() === "" || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s.trim()), "Enter a valid email"),
  latitude: z.string(), longitude: z.string(), service_area: z.string(), is_active: z.boolean(),
}).superRefine((v, ctx) => {
  const ll = validateLatLon(v.latitude, v.longitude);
  if (!ll.ok) {
    if (ll.errors.latitude) ctx.addIssue({ code: "custom", path: ["latitude"], message: ll.errors.latitude });
    if (ll.errors.longitude) ctx.addIssue({ code: "custom", path: ["longitude"], message: ll.errors.longitude });
  }
  const g = parseGeoJsonPolygon(v.service_area);
  if (!g.ok) ctx.addIssue({ code: "custom", path: ["service_area"], message: g.error });
});
type Values = z.infer<typeof schema>;

function Fields({ form, editing }: { form: UseFormReturn<Values>; editing: Pbs | null }) {
  const zones = useZones();
  return (
    <>
      <SelectField form={form} name="zone_id" label="Zone" options={(zones.data ?? []).map((z) => ({ value: String(z.id), label: `${z.code} \u2013 ${z.name}` }))}
        hint="A PBS's zone cannot be changed once it has measurements (zone history is not stored)." />
      <TextField form={form} name="code" label="Code" />
      <TextField form={form} name="name" label="Name" />
      <TextField form={form} name="address_line" label="Office address" />
      <div className="grid grid-cols-3 gap-2">
        <TextField form={form} name="division" label="Division" />
        <TextField form={form} name="district" label="District" />
        <TextField form={form} name="upazila" label="Upazila" />
      </div>
      <div className="grid grid-cols-3 gap-2">
        <TextField form={form} name="postal_code" label="Postal code" />
        <TextField form={form} name="contact_phone" label="Phone" />
        <TextField form={form} name="contact_email" label="Email" type="email" />
      </div>
      <div className="grid grid-cols-2 gap-2">
        <TextField form={form} name="latitude" label="Office latitude" hint="Leave both empty until verified." />
        <TextField form={form} name="longitude" label="Office longitude" />
      </div>
      <TextAreaField form={form} name="service_area" label="Service area (GeoJSON, optional)" rows={4}
        hint="Polygon or MultiPolygon in WGS84 [longitude, latitude]. Do not invent boundaries: leave empty if unknown." />
      {editing && <CheckboxField form={form} name="is_active" label="Active" />}
    </>
  );
}

function ZoneCell({ id }: { id: number }) {
  const zones = useZones();
  return <>{labelMap(zones.data, (z) => z.code).get(id) ?? `#${id}`}</>;
}

const FILTERS: readonly CrudFilter[] = [
  {
    key: "zone_id", label: "Zone", allLabel: "All zones",
    // the authorized Zone list (server-scoped): a PBS user sees only their own zone
    useOptions: function useZoneOptions() {
      const zones = useZones();
      return (zones.data ?? []).map((z) => ({ value: String(z.id), label: `${z.code} \u2013 ${z.name}` }));
    },
  },
  {
    key: "is_active", label: "Status", allLabel: "All",
    useOptions: () => [{ value: "true", label: "Active" }, { value: "false", label: "Inactive" }],
  },
];

const config: CrudConfig<Pbs, Values> = {
  title: "PBS organizations", entity: "PBS", queryKey: "pbs", manage: PERM.MASTER_DATA_MANAGE,
  list: (api, q) => api.pbs.list(q),
  create: (api, p) => api.pbs.create(p as Record<string, unknown>),
  update: (api, id, p) => api.pbs.update(id, p as Record<string, unknown>),
  remove: (api, id) => api.pbs.remove(id),
  columns: [
    col<Pbs>("Code", (p) => p.code), col<Pbs>("Name", (p) => p.name), col<Pbs>("Zone", (p) => <ZoneCell id={p.zone_id} />),
    col<Pbs>("District", (p) => p.district ?? "\u2014"),
    col<Pbs>("Location", (p) => (p.latitude !== null && p.longitude !== null ? `${p.latitude}, ${p.longitude}` : "Not set")),
    col<Pbs>("Status", (p) => <Badge tone={p.is_active ? "good" : "warn"}>{p.is_active ? "Active" : "Inactive"}</Badge>),
  ],
  schema,
  defaults: (p) => ({
    zone_id: p ? String(p.zone_id) : "", code: p?.code ?? "", name: p?.name ?? "", address_line: p?.address_line ?? "",
    division: p?.division ?? "", district: p?.district ?? "", upazila: p?.upazila ?? "", postal_code: p?.postal_code ?? "",
    contact_phone: p?.contact_phone ?? "", contact_email: p?.contact_email ?? "",
    latitude: p?.latitude != null ? String(p.latitude) : "", longitude: p?.longitude != null ? String(p.longitude) : "",
    service_area: p?.service_area ? JSON.stringify(p.service_area, null, 2) : "", is_active: p?.is_active ?? true,
  }),
  toPayload: (v, editing) => {
    const ll = validateLatLon(v.latitude, v.longitude);
    const geo = parseGeoJsonPolygon(v.service_area);
    return {
      zone_id: Number(v.zone_id), code: v.code, name: v.name, address_line: emptyToNull(v.address_line),
      division: emptyToNull(v.division), district: emptyToNull(v.district), upazila: emptyToNull(v.upazila),
      postal_code: emptyToNull(v.postal_code), contact_phone: emptyToNull(v.contact_phone), contact_email: emptyToNull(v.contact_email),
      latitude: ll.ok ? ll.latitude : null, longitude: ll.ok ? ll.longitude : null, service_area: geo.ok ? geo.value : null,
      ...(editing ? { is_active: v.is_active } : {}),
    };
  },
  Fields,
  describe: (p) => `${p.code} ${p.name}`,
  intro: "Every PBS belongs to exactly one Zone. Locations and boundaries stay empty until verified.",
  search: { label: "Search code, name or district", placeholder: "e.g. DHK, Dhaka PBS 1 or Gazipur" },
  filters: FILTERS,
};

export function PbsPage() {
  return <CrudPage config={config} />;
}
