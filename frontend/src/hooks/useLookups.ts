import { useQuery } from "@tanstack/react-query";
import type { Api } from "../api/endpoints";
import { fetchAllPages } from "../api/pagination";
import type { Feeder, Grid, Page, Pbs, Zone } from "../api/types";
import { useApi } from "./useApi";

/** Every row the current user may see, for dropdowns and id -> label lookups (paged internally, server-scoped). */
function useAll<T extends { id: number }>(key: string, fetchPage: (api: Api, offset: number, limit: number) => Promise<Page<T>>, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: ["lookup", key],
    enabled,
    staleTime: 5 * 60_000,
    queryFn: async () => (await fetchAllPages((offset, limit) => fetchPage(api, offset, limit))).items,
  });
}

export const useZones = (enabled = true) => useAll<Zone>("zones", (api, offset, limit) => api.zones.list({ offset, limit }), enabled);
export const useAllPbs = () => useAll<Pbs>("pbs", (api, offset, limit) => api.pbs.list({ offset, limit }));
export const useGrids = () => useAll<Grid>("grids", (api, offset, limit) => api.grids.list({ offset, limit }));
export const useFeeders = (enabled = true) => useAll<Feeder>("feeders", (api, offset, limit) => api.feeders.list({ offset, limit }), enabled);

export function labelMap<T extends { id: number }>(items: readonly T[] | undefined, label: (t: T) => string): Map<number, string> {
  return new Map((items ?? []).map((i) => [i.id, label(i)]));
}
