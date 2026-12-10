import { useQuery } from "@tanstack/react-query";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { can, PERM } from "../../lib/permissions";
import { delegationFrom, isRebAdmin, isSuperAdmin, type Delegation } from "../../lib/users";

const NONE: Delegation = new Set();

/**
 * D-05: the delegation in force, for a PBS admin's screens. A super admin or REB admin (R2: fixed authority) is never limited
 * by it (undefined = not consulted).
 * Until it has loaded, or if it fails, a PBS admin is offered NOTHING (fail closed); the server decides every request anyway.
 */
export function useDelegation(): { delegation: Delegation | undefined; loading: boolean; failed: boolean } {
  const api = useApi();
  const actor = useCurrentUser();
  const needed = can(actor, PERM.USERS_MANAGE) && !isSuperAdmin(actor) && !isRebAdmin(actor);
  const q = useQuery({ queryKey: ["admin-delegation", "current"], queryFn: () => api.adminDelegation.current(), enabled: needed });
  if (!needed) return { delegation: undefined, loading: false, failed: false };
  return { delegation: q.data ? delegationFrom(q.data.grants) : NONE, loading: q.isPending, failed: q.isError };
}
