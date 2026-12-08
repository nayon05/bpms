// Pure logic of the bundle-size budget check (the CLI in scripts/check-bundle-size.ts only reads files and gzips them).
// "Initial" = what index.html loads up front: its scripts, modulepreloads and stylesheets. Lazy route chunks are
// fetched on demand and are deliberately not counted. No React; verified by node:test.

export interface AssetSize { path: string; gzipBytes: number }
export interface BudgetReport { ok: boolean; totalKb: number; maxKb: number; lines: string[] }

const TAG = /<(script|link)\b([^>]*)>/gi;

function attr(tag: string, name: string): string | null {
  const m = new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, "i").exec(tag);
  return m ? (m[1] ?? m[2] ?? null) : null;
}

/** Local asset paths (relative to the dist folder, no leading slash or query) that index.html loads up front. */
export function initialAssetPaths(indexHtml: string): string[] {
  const found: string[] = [];
  for (const m of indexHtml.matchAll(TAG)) {
    const kind = (m[1] ?? "").toLowerCase();
    const attrs = m[2] ?? "";
    let ref: string | null = null;
    if (kind === "script") ref = attr(attrs, "src");
    else {
      const rel = (attr(attrs, "rel") ?? "").toLowerCase().split(/\s+/);
      if (rel.includes("stylesheet") || rel.includes("modulepreload")) ref = attr(attrs, "href");
    }
    if (ref === null || ref === "") continue;
    if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(ref)) continue;                       // external or protocol-relative: not part of our bundle
    const clean = (ref.split(/[?#]/)[0] ?? "").replace(/^\.?\//, "");
    if (clean !== "" && !found.includes(clean)) found.push(clean);
  }
  return found;
}

const kb = (bytes: number) => bytes / 1000;

export function budgetReport(sizes: readonly AssetSize[], maxKb: number): BudgetReport {
  const total = sizes.reduce((sum, s) => sum + s.gzipBytes, 0);
  const totalKb = kb(total);
  const lines = [...sizes].sort((a, b) => b.gzipBytes - a.gzipBytes).map((s) => `${kb(s.gzipBytes).toFixed(1).padStart(8)} kB gzip  ${s.path}`);
  const ok = totalKb <= maxKb;
  lines.push(`${totalKb.toFixed(1).padStart(8)} kB gzip  TOTAL initial load (budget ${maxKb} kB) - ${ok ? "within budget" : "OVER BUDGET"}`);
  return { ok, totalKb, maxKb, lines };
}
