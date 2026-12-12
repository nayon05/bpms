import { useQuery } from "@tanstack/react-query";
import { Select } from "../components/ui/Input";
import { useApi } from "./useApi";

/** PBS visible to the current user (the server already scopes the list). */
export function usePbsList() {
  const api = useApi();
  return useQuery({ queryKey: ["pbs", "options"], queryFn: () => api.pbs.list({ limit: 200 }), staleTime: 5 * 60_000 });
}

/** The PBS the account may read (the server scopes the list). `zoneId` narrows it to one Zone's PBS. */
export function PbsSelect({ id, value, onChange, allowAll = false, zoneId = null }: {
  id: string; value: number | null; onChange: (v: number | null) => void; allowAll?: boolean; zoneId?: number | null;
}) {
  const q = usePbsList();
  const items = (q.data?.items ?? []).filter((p) => zoneId === null || p.zone_id === zoneId);
  return (
    <Select id={id} value={value ?? ""} disabled={q.isPending} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}>
      {allowAll && <option value="">{zoneId === null ? "All PBS" : "All PBS in this zone"}</option>}
      {!allowAll && value === null && <option value="">Select a PBS</option>}
      {items.map((p) => <option key={p.id} value={p.id}>{p.code} – {p.name}</option>)}
    </Select>
  );
}
