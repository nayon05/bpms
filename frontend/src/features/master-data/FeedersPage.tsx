import type { UseFormReturn } from "react-hook-form";
import { z } from "zod";
import type { Feeder } from "../../api/types";
import { col } from "../../components/tables/DataTable";
import { Badge } from "../../components/ui/Badge";
import { useGrids, labelMap } from "../../hooks/useLookups";
import { PERM } from "../../lib/permissions";
import { CrudPage, type CrudConfig, type CrudFilter } from "./CrudPage";
import { SelectField, TextField } from "./fields";

const schema = z.object({
  grid_id: z.string().min(1, "Choose a grid"),
  code: z.string().trim().min(1, "Required").max(32, "At most 32 characters"),
  name: z.string().trim().min(1, "Required").max(200, "At most 200 characters"),
});
type Values = z.infer<typeof schema>;

function Fields({ form, editing }: { form: UseFormReturn<Values>; editing: Feeder | null }) {
  const grids = useGrids();
  const labels = labelMap(grids.data, (g) => `${g.code} \u2013 ${g.name}`);
  return (
    <>
      {editing ? (
        // A feeder never moves between grids (it would rewrite Grid report history), so the grid is shown, not editable.
        <p className="mb-3 text-sm"><span className="font-medium">Grid:</span> {labels.get(editing.grid_id) ?? `#${editing.grid_id}`} <span className="text-xs text-slate-600">(cannot be changed)</span></p>
      ) : (
        <SelectField form={form} name="grid_id" label="Grid" options={(grids.data ?? []).map((g) => ({ value: String(g.id), label: `${g.code} \u2013 ${g.name}` }))} />
      )}
      <TextField form={form} name="code" label="Code" hint="Unique within its grid." />
      <TextField form={form} name="name" label="Name" />
    </>
  );
}

function GridCell({ id }: { id: number }) {
  const grids = useGrids();
  return <>{labelMap(grids.data, (g) => g.code).get(id) ?? `#${id}`}</>;
}

const FILTERS: readonly CrudFilter[] = [
  {
    key: "grid_id", label: "Grid", allLabel: "All grids",
    // the grids this user may see (server-scoped): a PBS user sees only grids feeding their PBS
    useOptions: function useGridOptions() {
      const grids = useGrids();
      return (grids.data ?? []).map((g) => ({ value: String(g.id), label: `${g.code} \u2013 ${g.name}` }));
    },
  },
  {
    key: "is_active", label: "Status", allLabel: "All",
    useOptions: () => [{ value: "true", label: "Active" }, { value: "false", label: "Inactive" }],
  },
];

const config: CrudConfig<Feeder, Values> = {
  title: "Feeders", entity: "feeder", queryKey: "feeders", manage: PERM.MASTER_DATA_MANAGE,
  list: (api, q) => api.feeders.list(q),
  create: (api, p) => api.feeders.create(p as { grid_id: number; code: string; name: string }),
  update: (api, id, p) => api.feeders.update(id, p as { code: string; name: string }),
  remove: (api, id) => api.feeders.remove(id),
  columns: [
    col<Feeder>("Code", (f) => f.code), col<Feeder>("Name", (f) => f.name),
    col<Feeder>("Grid", (f) => <GridCell id={f.grid_id} />),
    col<Feeder>("Status", (f) => <Badge tone={f.is_active ? "good" : "warn"}>{f.is_active ? "Active" : "Inactive"}</Badge>),
  ],
  schema,
  defaults: (f) => ({ grid_id: f ? String(f.grid_id) : "", code: f?.code ?? "", name: f?.name ?? "" }),
  toPayload: (v, editing) => (editing ? { code: v.code, name: v.name } : { grid_id: Number(v.grid_id), code: v.code, name: v.name }),
  Fields,
  describe: (f) => `${f.code} ${f.name}`,
  intro: "A feeder belongs to exactly one grid. Which PBS it serves is decided by its dated assignments, not by the grid.",
  search: { label: "Search code or name", placeholder: "e.g. F-01 or Mirpur" },
  filters: FILTERS,
};

export function FeedersPage() {
  return <CrudPage config={config} />;
}
