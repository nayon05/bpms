import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { resolvePolicy, type Policy } from "../lib/policy";
import { useApi } from "./useApi";

/** The server's non-secret policy flags (GET /meta). Until they arrive, or if the call fails, safe defaults apply. */
export function usePolicy(): Policy {
  const api = useApi();
  const query = useQuery({ queryKey: ["meta"], queryFn: () => api.meta(), staleTime: 10 * 60_000 });
  return useMemo(() => resolvePolicy(query.data), [query.data]);
}
