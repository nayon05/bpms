import type { UseFormReturn } from "react-hook-form";
import { z } from "zod";
import type { Zone } from "../../api/types";
import { col } from "../../components/tables/DataTable";
import { PERM } from "../../lib/permissions";
import { CrudPage, type CrudConfig } from "./CrudPage";
import { TextField } from "./fields";

const schema = z.object({
  code: z.string().trim().min(1, "Required").max(32, "At most 32 characters"),
  name: z.string().trim().min(1, "Required").max(200, "At most 200 characters"),
});
type Values = z.infer<typeof schema>;

function Fields({ form }: { form: UseFormReturn<Values> }) {
  return (
    <>
      <TextField form={form} name="code" label="Code" />
      <TextField form={form} name="name" label="Name" />
    </>
  );
}

const config: CrudConfig<Zone, Values> = {
  title: "Zones", entity: "zone", queryKey: "zones", manage: PERM.MASTER_DATA_MANAGE,
  list: (api, q) => api.zones.list(q),
  create: (api, p) => api.zones.create(p as Values),
  update: (api, id, p) => api.zones.update(id, p as Values),
  remove: (api, id) => api.zones.remove(id),
  columns: [col<Zone>("Code", (z) => z.code), col<Zone>("Name", (z) => z.name)],
  schema,
  defaults: (z) => ({ code: z?.code ?? "", name: z?.name ?? "" }),
  toPayload: (v) => ({ code: v.code, name: v.name }),
  Fields,
  describe: (z) => `${z.code} ${z.name}`,
  intro: "A Zone groups PBS organizations. Every PBS belongs to exactly one Zone.",
  search: { label: "Search code or name", placeholder: "e.g. DHK or Dhaka" },
};

export function ZonesPage() {
  return <CrudPage config={config} />;
}
