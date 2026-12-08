// Fails when the initial JS+CSS that index.html loads exceeds the gzip budget. Run after `npm run build`.
//   node scripts/check-bundle-size.ts [--dist dist] [--max-kb 250]
// Sizes are measured at gzip level 9; a real server may compress slightly less, so treat the budget as a guide.
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { gzipSync } from "node:zlib";
import { budgetReport, initialAssetPaths } from "../src/lib/bundle.ts";

const args = process.argv.slice(2);
const opt = (name: string, fallback: string): string => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] !== undefined ? (args[i + 1] as string) : fallback;
};
const fail = (message: string): never => { console.error(`check-bundle-size: ${message}`); process.exit(2); };

const dist = resolve(opt("--dist", "dist"));
const maxKb = Number(opt("--max-kb", "250"));
if (!Number.isFinite(maxKb) || maxKb <= 0) fail("--max-kb must be a positive number");

const indexPath = join(dist, "index.html");
if (!existsSync(indexPath)) fail(`${indexPath} not found; run \`npm run build\` first`);

const paths = initialAssetPaths(readFileSync(indexPath, "utf8"));
if (paths.length === 0) fail("no initial assets found in index.html; refusing to report success for an empty measurement");

const sizes = paths.map((p) => {
  const file = join(dist, p);
  if (!existsSync(file)) return fail(`index.html references ${p}, which is missing from ${dist}`);
  return { path: p, gzipBytes: gzipSync(readFileSync(file), { level: 9 }).length };
});

const report = budgetReport(sizes, maxKb);
console.log(report.lines.join("\n"));
process.exit(report.ok ? 0 : 1);
