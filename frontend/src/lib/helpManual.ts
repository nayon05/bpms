// Pure helpers for the Help page (no React; verified by node:test). The manual itself comes only from GET /help/manual, which
// returns the caller's own manual: nothing here can name, list or fetch another role's manual.
import type { HelpManual, ManualBlock, ManualSection, ManualSpan } from "../api/types.ts";
import { canAccessPath, type CurrentUser } from "./permissions.ts";

const spansText = (spans: readonly ManualSpan[]) => spans.map((s) => s.text).join("");

export function blockText(block: ManualBlock): string {
  switch (block.kind) {
    case "paragraph":
    case "note":
      return spansText(block.spans);
    case "list":
      return block.items.map(spansText).join(" ");
    case "table":
      return [...block.header, ...block.rows.flat()].map(spansText).join(" ");
  }
}

export function sectionText(section: ManualSection): string {
  return [section.title, ...section.blocks.map(blockText)].join(" ");
}

const words = (query: string) => query.toLowerCase().split(/\s+/).filter(Boolean);

/**
 * Sections matching every word of the query (case-insensitive), in manual order. A matching `###` brings its `##` along so the
 * result still reads in context; a matching `##` does not bring all its subsections. An empty query returns everything.
 */
export function searchSections(sections: readonly ManualSection[], query: string): ManualSection[] {
  const terms = words(query);
  if (terms.length === 0) return [...sections];
  const matches = (s: ManualSection) => {
    const text = sectionText(s).toLowerCase();
    return terms.every((t) => text.includes(t));
  };
  const keep = new Set<ManualSection>();
  let parent: ManualSection | null = null;
  for (const s of sections) {
    if (s.level <= 2) parent = s;
    if (!matches(s)) continue;
    if (s.level > 2 && parent) keep.add(parent);
    keep.add(s);
  }
  return sections.filter((s) => keep.has(s));
}

/** Why there is no manual, in words. Never suggests another role's manual. */
export function fallbackMessage(reason: HelpManual["reason"]): string {
  switch (reason) {
    case "no_single_role":
      return "Your account does not have exactly one recognised role, so no user manual can be chosen for it. Ask an administrator to check your role.";
    case "not_available":
      return "The user manual for your role is not available yet. Ask your administrator for help in the meantime.";
    default:
      return "No user manual is available for your account.";
  }
}

/** A manual link or section route becomes clickable only when this user may open that page (the router guards it anyway). */
export function linkablePath(user: CurrentUser | null | undefined, href: string | null | undefined): string | null {
  if (!href || !href.startsWith("/") || href.startsWith("//")) return null;
  return canAccessPath(user, href) ? href : null;
}
