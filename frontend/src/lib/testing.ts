// Test helpers (kept out of the production bundle: only imported by *.test.ts).
import { ROLE_PERMISSIONS } from "../contract/generated.ts";
import type { CurrentUser } from "./permissions.ts";

export type RoleName = keyof typeof ROLE_PERMISSIONS;

export function makeUser(role: RoleName, pbsId: number | null = 7, id = 1): CurrentUser {
  const superAdmin = role === "SUPER_ADMIN";
  return {
    id,
    email: `${role.toLowerCase()}@example.test`,
    pbs_id: superAdmin ? null : pbsId,
    roles: [role],
    permissions: [...ROLE_PERMISSIONS[role]],
    scope: superAdmin ? "ALL" : pbsId === null ? "NONE" : "PBS",
    scope_pbs_id: superAdmin ? null : pbsId,
  };
}
