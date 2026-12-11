// Keeps the role user manuals (backend/app/features/help/manuals/*.md) in step with the menu and the role contract: every page a
// role can open has exactly one section, no section documents a page the role cannot open, and no section names a permission the
// role does not hold. No React; run by `npm run check:manuals` and verified by node:test. The manuals' full format is checked by
// the backend parser (tests/unit/test_help_manuals.py); this only reads headings, markers and links.
import { ROLE_PERMISSIONS } from "../contract/generated.ts";
import { NAV_ITEMS } from "./permissions.ts";

export type RoleName = keyof typeof ROLE_PERMISSIONS;
export const ROLE_NAMES = Object.keys(ROLE_PERMISSIONS) as RoleName[];

/** Pages every signed-in user has besides the menu (not in NAV_ITEMS). A manual may document them. */
export const ALWAYS_AVAILABLE_ROUTES: readonly string[] = ["/profile", "/help"];

/** Roles whose manual is not written yet (phased delivery). Must shrink to empty; a written manual listed here is an error. */
export const PENDING_MANUALS: readonly RoleName[] = [];

/** Same convention as the backend's ROLE_MANUAL_FILES (asserted there): PBS_OPERATOR -> pbs-operator.md. */
export function manualFileName(role: string): string {
  return `${role.toLowerCase().replace(/_/g, "-")}.md`;
}

interface OutlineSection { line: number; title: string; level: number; route: string | null; requires: string[] | null }
export interface ManualOutline { role: string | null; sections: OutlineSection[]; links: { line: number; href: string }[] }

const MARKER = /^<!--\s*(role|route|requires)\s*:\s*(.*?)\s*-->$/;
const HEADING = /^(#{2,3})\s+(.*\S)\s*$/;
const LINK = /\[[^\]]+\]\(([^)\s]+)\)/g;

export function outline(source: string): ManualOutline {
  const out: ManualOutline = { role: null, sections: [], links: [] };
  source.split(/\r?\n/).forEach((raw, i) => {
    const line = raw.trim();
    const n = i + 1;
    const heading = HEADING.exec(line);
    if (heading) {
      out.sections.push({ line: n, title: heading[2]!, level: heading[1]!.length, route: null, requires: null });
      return;
    }
    const marker = MARKER.exec(line);
    if (marker) {
      const [, key, value] = marker as unknown as [string, string, string];
      const current = out.sections[out.sections.length - 1];
      if (key === "role") out.role = value;
      else if (current && key === "route") current.route = value;
      else if (current) current.requires = value.split(",").map((p) => p.trim()).filter(Boolean);
      return;
    }
    for (const m of line.matchAll(LINK)) out.links.push({ line: n, href: m[1]! });
  });
  return out;
}

const sameSet = (a: readonly string[], b: readonly string[]) => a.length === b.length && a.every((x) => b.includes(x));

/** Problems with one role's manual (empty = in step). */
export function checkManual(role: RoleName, source: string): string[] {
  const file = manualFileName(role);
  const held = ROLE_PERMISSIONS[role] as readonly string[];
  const visible = NAV_ITEMS.filter((item) => (item.anyOf as readonly string[]).some((p) => held.includes(p)));
  const allowedRoutes = new Set([...visible.map((i) => i.path), ...ALWAYS_AVAILABLE_ROUTES]);
  const o = outline(source);
  const problems: string[] = [];

  if (o.role !== role) problems.push(`${file}: declares role ${o.role ?? "(none)"}, expected ${role}`);

  const seen = new Map<string, number>();
  for (const s of o.sections) {
    if (s.requires) {
      for (const p of s.requires.filter((x) => !held.includes(x))) {
        problems.push(`${file}:${s.line} "${s.title}" requires ${p}, which ${role} does not hold`);
      }
    }
    if (!s.route) continue;
    if (seen.has(s.route)) problems.push(`${file}:${s.line} route ${s.route} is documented twice (also line ${seen.get(s.route)})`);
    seen.set(s.route, s.line);
    if (!allowedRoutes.has(s.route)) {
      problems.push(`${file}:${s.line} documents ${s.route}, which ${role} cannot open`);
      continue;
    }
    const item = visible.find((i) => i.path === s.route);
    if (item && !sameSet(s.requires ?? [], item.anyOf as readonly string[])) {
      problems.push(`${file}:${s.line} "${s.title}" must carry <!-- requires: ${item.anyOf.join(", ")} --> (the menu rule for ${s.route})`);
    }
  }
  for (const item of visible) {
    if (!seen.has(item.path)) problems.push(`${file}: no section for "${item.label}" (${item.path}), which ${role} can open`);
  }
  for (const l of o.links) {
    if (!allowedRoutes.has(l.href)) problems.push(`${file}:${l.line} links to ${l.href}, which ${role} cannot open`);
  }
  return problems;
}

/** Every role: problems, plus the roles still pending. `read` returns a manual's text or null when the file does not exist. */
export function checkAllManuals(read: (fileName: string) => string | null): { problems: string[]; pending: RoleName[] } {
  const problems: string[] = [];
  const pending: RoleName[] = [];
  for (const role of ROLE_NAMES) {
    const source = read(manualFileName(role));
    const isPending = PENDING_MANUALS.includes(role);
    if (source === null) {
      if (isPending) pending.push(role);
      else problems.push(`${manualFileName(role)}: missing (the manual for ${role})`);
      continue;
    }
    if (isPending) problems.push(`${manualFileName(role)} exists: remove ${role} from PENDING_MANUALS`);
    problems.push(...checkManual(role, source));
  }
  return { problems, pending };
}
