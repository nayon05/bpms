// Writes (or with --check, verifies) docs/screen-permissions.md, generated from the code so it cannot drift.
//   node scripts/gen-docs.ts [--check]
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { screenMatrix } from "../src/lib/screenMatrix.ts";

const target = resolve(import.meta.dirname, "../../docs/screen-permissions.md");
const next = screenMatrix();
const normalise = (s: string) => s.replace(/\r\n/g, "\n");        // a Windows checkout with autocrlf must not fail the check

if (process.argv.includes("--check")) {
  const current = existsSync(target) ? normalise(readFileSync(target, "utf8")) : "";
  if (current !== next) {
    console.error("docs/screen-permissions.md is out of date. Run `npm run gen:docs` in frontend/ and commit the result.");
    process.exit(1);
  }
  console.log("docs/screen-permissions.md is up to date");
} else {
  writeFileSync(target, next, "utf8");
  console.log(`wrote ${target}`);
}
