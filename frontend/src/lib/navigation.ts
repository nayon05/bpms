// Pure helpers for the sidebar and top bar (no React; verified by node:test). Visibility rules live in permissions.ts.
import { NAV_SECTIONS, itemForPath, type CurrentUser, type NavItem, type NavSection } from "./permissions.ts";

export interface NavGroup {
  section: NavSection;
  items: NavItem[];
}

/** Visible items grouped by section, in NAV_SECTIONS order; empty sections are dropped. Item order is preserved. */
export function groupNav(items: readonly NavItem[]): NavGroup[] {
  return NAV_SECTIONS.map((section) => ({ section, items: items.filter((i) => i.section === section) })).filter((g) => g.items.length > 0);
}

const ACRONYMS = new Set(["PBS", "REB", "TOU"]);

/** "PBS_REPORT_VIEWER" -> "PBS report viewer", "SUPER_ADMIN" -> "Super admin". */
export function roleLabel(role: string): string {
  const words = role.split("_").filter(Boolean).map((w) => (ACRONYMS.has(w) ? w : w.toLowerCase()));
  if (words.length === 0) return role;
  const [first, ...rest] = words as [string, ...string[]];
  return [first.charAt(0).toUpperCase() + first.slice(1), ...rest].join(" ");
}

/** What data the account can read, in words. UI hint only: the server enforces scope. */
export function scopeLabel(user: CurrentUser): string {
  const extra = user.extra_pbs_ids?.length ?? 0;
  switch (user.scope) {
    case "ALL":
      return "All PBS";
    case "PBS": {
      const home = user.scope_pbs_id === null ? "Own PBS" : `PBS #${user.scope_pbs_id}`;
      return extra > 0 ? `${home} + ${extra} granted` : home;
    }
    case "GRANTED":
      return extra === 0 ? "No PBS granted" : `${extra} granted PBS`;
    default:
      return "No PBS assigned";
  }
}

/** Up to two letters for the avatar, from the email's local part ("jane.doe@x" -> "JD", "ops@x" -> "OP"). */
export function initials(email: string): string {
  const local = email.split("@")[0] ?? "";
  const parts = local.split(/[._\-+]+/).filter(Boolean);
  const letters = parts.length >= 2 ? `${parts[0]!.charAt(0)}${parts[1]!.charAt(0)}` : local.slice(0, 2);
  return letters.toUpperCase() || "?";
}

const OTHER_PAGES: Record<string, string> = { "/profile": "Profile", "/help": "Help" };

/** Section and page title for the top bar; null on pages outside the menu (home redirect, not found). */
export function pageTrail(pathname: string): { section: string | null; label: string } | null {
  const item = itemForPath(pathname);
  if (item) return { section: item.section, label: item.label };
  const other = OTHER_PAGES[pathname];
  return other ? { section: null, label: other } : null;
}
