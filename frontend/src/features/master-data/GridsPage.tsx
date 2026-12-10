import type { UseFormReturn } from "react-hook-form";
import { z } from "zod";
import type { Grid } from "../../api/types";
import { col } from "../../components/tables/DataTable";
import { Badge } from "../../components/ui/Badge";
import { parseGeoJsonPolygon, validateLatLon } from "../../lib/geo";
import { PERM } from "../../lib/permissions";
import { CrudPage, type CrudConfig } from "./CrudPage";
import { CheckboxField, TextAreaField, TextField, emptyToNull } from "./fields";

const schema = z.object({
  code: z.string().trim().min(1, "Required").max(32, "At most 32 characters"),
  name: z.string().trim().min(1, "Required").max(200, "At most 200 characters"),
  address_line: z.string().max(500), division: z.string().max(100), district: z.string().max(100), upazila: z.string().max(100),
  elevation_m: z.string().refine((s) => s.trim() === "" || /^-?\d+(\.\d{1,2})?$/.test(s.trim()), "Use a number with at most 2 decimals"),
  latitude: z.string(), longitude: z.string(), site_boundary: z.string(), is_active: z.boolean(),
}).superRefine((v, ctx) => {
  const ll = validateLatLon(v.latitude, v.longitude);
  if (!ll.ok) {
    if (ll.errors.latitude) ctx.addIssue({ code: "custom", path: ["latitude"], message: ll.errors.latitude });
    if (ll.errors.longitude) ctx.addIssue({ code: "custom", path: ["longitude"], message: ll.errors.longitude });
  }
  const g = parseGeoJsonPolygon(v.site_boundary);
  if (!g.ok) ctx.addIssue({ code: "custom", path: ["site_boundary"], message: g.error });
});
type Values = z.infer<typeof schema>;

function Fields({ form, editing }: { form: UseFormReturn<Values>; editing: Grid | null }) {
  return (
    <>
      <TextField form={form} name="code" label="Code" />
      <TextField form={form} name="name" label="Name" />
      <TextField form={form} name="address_line" label="Address" />
      <div className="grid grid-cols-3 gap-2">
        <TextField form={form} name="division" label="Division" />
        <TextField form={form} name="district" label="District" />
        <TextField form={form} name="upazila" label="Upazila" />
      </div>
      <TextField form={form} name="elevation_m" label="Elevation (m)" hint="Optional." />
      <div className="grid grid-cols-2 gap-2">
        <TextField form={form} name="latitude" label="Latitude" hint="Leave both empty until verified." />
        <TextField form={form} name="longitude" label="Longitude" />
      </div>
      <TextAreaField form={form} name="site_boundary" label="Site boundary (GeoJSON, optional)" rows={4}
        hint="The physical outline of the substation site. It is NOT an electrical service or coverage area." />
      {editing && <CheckboxField form={form} name="is_active" label="Active" />}
    </>
  );
}

const config: CrudConfig<Grid, Values> = {
  title: "Grids", entity: "grid", queryKey: "grids", manage: PERM.MASTER_DATA_MANAGE,
  list: (api, q) => api.grids.list(q),
  create: (api, p) => api.grids.create(p as Record<string, unknown>),
  update: (api, id, p) => api.grids.update(id, p as Record<string, unknown>),
  remove: (api, id) => api.grids.remove(id),
  columns: [
    col<Grid>("Code", (g) => g.code), col<Grid>("Name", (g) => g.name), col<Grid>("District", (g) => g.district ?? "\u2014"),
    col<Grid>("Location", (g) => (g.latitude !== null && g.longitude !== null ? `${g.latitude}, ${g.longitude}` : "Not set")),
    col<Grid>("Status", (g) => <Badge tone={g.is_active ? "good" : "warn"}>{g.is_active ? "Active" : "Inactive"}</Badge>),
  ],
  schema,
  defaults: (g) => ({
    code: g?.code ?? "", name: g?.name ?? "", address_line: g?.address_line ?? "", division: g?.division ?? "",
    district: g?.district ?? "", upazila: g?.upazila ?? "", elevation_m: g?.elevation_m ?? "",
    latitude: g?.latitude != null ? String(g.latitude) : "", longitude: g?.longitude != null ? String(g.longitude) : "",
    site_boundary: g?.site_boundary ? JSON.stringify(g.site_boundary, null, 2) : "", is_active: g?.is_active ?? true,
  }),
  toPayload: (v, editing) => {
    const ll = validateLatLon(v.latitude, v.longitude);
    const geo = parseGeoJsonPolygon(v.site_boundary);
    return {
      code: v.code, name: v.name, address_line: emptyToNull(v.address_line), division: emptyToNull(v.division),
      district: emptyToNull(v.district), upazila: emptyToNull(v.upazila), elevation_m: emptyToNull(v.elevation_m),
      latitude: ll.ok ? ll.latitude : null, longitude: ll.ok ? ll.longitude : null, site_boundary: geo.ok ? geo.value : null,
      ...(editing ? { is_active: v.is_active } : {}),
    };
  },
  Fields,
  describe: (g) => `${g.code} ${g.name}`,
  intro: "A Grid is a substation with many feeders. A grid is not assigned to a Zone or a PBS: that relationship comes from its feeders' dated assignments.",
  search: { label: "Search code, name or district", placeholder: "e.g. AGR, Aminbazar or Dhaka" },
};

export function GridsPage() {
  return <CrudPage config={config} />;
}
