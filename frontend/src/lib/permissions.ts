// Permission-aware navigation RULES (UI hints only: the backend enforces every permission and PBS scope).
import { PERMISSIONS } from "../contract/generated.ts";

export const PERM = PERMISSIONS;
export type Permission = (typeof PERMISSIONS)[keyof typeof PERMISSIONS];
/** R1 (0039): GRANTED = a REB report viewer, who reads exactly the PBS granted to it now (no home PBS). */
export type ScopeKind = "ALL" | "PBS" | "GRANTED" | "NONE";

export interface CurrentUser {
  id: number;
  email: string;
  pbs_id: number | null;
  roles: string[];
  permissions: string[];
  scope: ScopeKind;
  scope_pbs_id: number | null;
  /** D-04: extra PBS a report viewer may read now (home PBS not included); absent on older servers. */
  extra_pbs_ids?: number[];
  /** True while the account holds an administrator-issued temporary password (the server refuses everything else). */
  must_change_password?: boolean;
  /** Display only: the name of `pbs_id` (absent on older servers). */
  pbs_name?: string | null;
}

/** Menu groups, in the order the sidebar shows them. */
export const NAV_SECTIONS = ["Forecasting", "Operations", "Master data", "Schedules", "System"] as const;
export type NavSection = (typeof NAV_SECTIONS)[number];
/** Icon key, drawn by components/layout/NavIcon.tsx (kept as a string here so this file stays free of React). */
export type NavIconName =
  | "dashboard" | "model" | "training" | "target" | "pipeline"
  | "map" | "entry" | "review" | "report" | "flag"
  | "zone" | "pbs" | "grid" | "feeder" | "assignment"
  | "schedule" | "tou" | "users" | "audit";
export interface NavItem {
  path: string;
  label: string;
  section: NavSection;
  icon: NavIconName;
  anyOf: readonly Permission[];
}

export const NAV_ITEMS: readonly NavItem[] = [
  { path: "/forecast", label: "Forecast dashboard", section: "Forecasting", icon: "dashboard", anyOf: [PERM.FORECAST_READ] },
  { path: "/forecasting/zones", label: "Zone forecast", section: "Forecasting", icon: "zone", anyOf: [PERM.FORECAST_ZONE_READ] },
  { path: "/forecasting/breb", label: "BREB forecast", section: "Forecasting", icon: "zone", anyOf: [PERM.FORECAST_ZONE_READ] },
  { path: "/forecasting/grids", label: "Grid forecast", section: "Forecasting", icon: "grid", anyOf: [PERM.FORECAST_GRID_READ] },
  { path: "/forecasting/models", label: "Models", section: "Forecasting", icon: "model", anyOf: [PERM.FORECAST_READ] },
  { path: "/forecasting/training", label: "Training runs", section: "Forecasting", icon: "training", anyOf: [PERM.FORECAST_READ] },
  { path: "/forecasting/targets", label: "Target definitions", section: "Forecasting", icon: "target", anyOf: [PERM.FORECAST_READ] },
  { path: "/forecasting/status", label: "Pipeline status", section: "Forecasting", icon: "pipeline", anyOf: [PERM.FORECAST_TRAIN] },
  { path: "/map", label: "Map", section: "Operations", icon: "map", anyOf: [PERM.MASTER_DATA_READ] },
  { path: "/entries/enter", label: "Hourly entry", section: "Operations", icon: "entry", anyOf: [PERM.ENTRIES_WRITE] },
  { path: "/entries/review", label: "Entry review", section: "Operations", icon: "review", anyOf: [PERM.ENTRIES_READ] },
  { path: "/reports", label: "Reports", section: "Operations", icon: "report", anyOf: [PERM.REPORTS_READ] },
  { path: "/anomalies", label: "Data flags", section: "Operations", icon: "flag", anyOf: [PERM.REPORTS_READ] },
  { path: "/admin/zones", label: "Zones", section: "Master data", icon: "zone", anyOf: [PERM.MASTER_DATA_READ] },
  { path: "/admin/pbs", label: "PBS", section: "Master data", icon: "pbs", anyOf: [PERM.MASTER_DATA_READ] },
  { path: "/admin/grids", label: "Grids", section: "Master data", icon: "grid", anyOf: [PERM.MASTER_DATA_READ] },
  { path: "/admin/feeders", label: "Feeders", section: "Master data", icon: "feeder", anyOf: [PERM.MASTER_DATA_READ] },
  { path: "/admin/assignments", label: "Feeder assignments", section: "Master data", icon: "assignment", anyOf: [PERM.MASTER_DATA_READ] },
  { path: "/admin/schedules", label: "Operational schedules", section: "Schedules", icon: "schedule", anyOf: [PERM.SCHEDULES_READ] },
  { path: "/admin/tou", label: "TOU schedules", section: "Schedules", icon: "tou", anyOf: [PERM.SCHEDULES_READ] },
  { path: "/admin/users", label: "Users", section: "System", icon: "users", anyOf: [PERM.USERS_READ] },
  { path: "/admin/audit", label: "Audit log", section: "System", icon: "audit", anyOf: [PERM.AUDIT_READ] },
];

export function can(user: CurrentUser | null | undefined, perm: Permission): boolean {
  return !!user && user.permissions.includes(perm);
}

export function canAny(user: CurrentUser | null | undefined, perms: readonly Permission[]): boolean {
  return perms.some((p) => can(user, p));
}

/** A non-super account without a PBS has no data scope: the server denies every data request for it. */
export function hasDataScope(user: CurrentUser | null | undefined): boolean {
  return !!user && user.scope !== "NONE";
}

/** The only page a person with a temporary password may use: it holds the change-password form. */
export const FORCED_PASSWORD_PATH = "/profile";

export function mustChangePassword(user: CurrentUser | null | undefined): boolean {
  return !!user && user.must_change_password === true;
}

/**
 * Where to send a person who must change their password and is somewhere else; null when no redirect is needed.
 * UX only: the server answers 403 password_change_required to every other request regardless.
 */
export function forcedPasswordRedirect(user: CurrentUser | null | undefined, pathname: string): string | null {
  if (!mustChangePassword(user)) return null;
  return pathname === FORCED_PASSWORD_PATH ? null : FORCED_PASSWORD_PATH;
}

export function visibleNav(user: CurrentUser | null | undefined): NavItem[] {
  if (!user || !hasDataScope(user) || mustChangePassword(user)) return [];
  return NAV_ITEMS.filter((item) => canAny(user, item.anyOf));
}

/** The menu item a path belongs to (longest matching prefix), if any. */
export function itemForPath(path: string): NavItem | undefined {
  const matches = NAV_ITEMS.filter((i) => path === i.path || path.startsWith(i.path + "/"));
  return matches.sort((a, b) => b.path.length - a.path.length)[0];
}

/** Route guard decision for known pages; unknown paths (login, profile) are decided by authentication alone. */
export function canAccessPath(user: CurrentUser | null | undefined, path: string): boolean {
  if (mustChangePassword(user)) return path === FORCED_PASSWORD_PATH;
  const item = itemForPath(path);
  if (!item) return !!user;
  return hasDataScope(user) && canAny(user, item.anyOf);
}

export function homePath(user: CurrentUser | null | undefined): string {
  return visibleNav(user)[0]?.path ?? "/profile";
}
