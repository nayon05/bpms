// Guards for the test scaffolding itself: no credentials in the e2e specs, the tooling declared and git-ignored, and every flow that
// needs credentials skips itself when they are missing (so a plain `npm run e2e` never fails for lack of a login).
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

const ROOT = join(import.meta.dirname, "..", "..");
const read = (...p: string[]) => readFileSync(join(ROOT, ...p), "utf8");
const specs = readdirSync(join(ROOT, "e2e", "tests")).filter((f) => f.endsWith(".spec.ts"));

test("e2e specs and helpers contain no credentials or real addresses", () => {
  for (const file of [...specs, "helpers.ts"]) {
    const text = read("e2e", "tests", file);
    assert.doesNotMatch(text, /password\s*[:=]\s*["'`][^"'`]{6,}["'`]/i, `${file}: a literal password`);
    // match the DOMAIN alone: an address built from a template (`${prefix}@...`) has no literal local part to match
    for (const domain of text.match(/@[\w-]+\.[\w.-]+/g) ?? []) assert.equal(domain, "@example.test", `${file}: ${domain}`);
  }
});

test("every spec that needs a super administrator skips itself when the credentials are missing", () => {
  for (const file of specs) {
    const text = read("e2e", "tests", file);
    if (/\bSUPER\b/.test(text)) assert.match(text, /test\.skip\(!hasSuper, NEEDS_SUPER\)/, `${file} would fail instead of skipping`);
  }
  assert.ok(specs.length >= 4);
});

test("the test tooling is declared, scripted and its output is git-ignored", () => {
  const pkg = JSON.parse(read("package.json")) as { devDependencies: Record<string, string>; scripts: Record<string, string> };
  for (const dep of ["vitest-axe", "@vitest/coverage-v8", "@playwright/test", "@axe-core/playwright"]) assert.ok(pkg.devDependencies[dep], dep);
  assert.match(pkg.devDependencies["@vitest/coverage-v8"] ?? "", /\^2\./);                    // must track the installed vitest major
  assert.match(pkg.devDependencies["vitest"] ?? "", /\^2\./);
  assert.equal(pkg.scripts["e2e"], "playwright test --config e2e/playwright.config.ts");
  assert.equal(pkg.scripts["test:coverage"], "vitest run --coverage");
  const ignore = readFileSync(join(ROOT, "..", ".gitignore"), "utf8");
  for (const entry of ["playwright-report/", "test-results/", "coverage/"]) assert.ok(ignore.includes(entry), entry);
});

test("coverage is a guide, not a gate, and never counts the tests themselves", () => {
  const cfg = read("vite.config.ts");
  assert.match(cfg, /provider: "v8"/);
  assert.doesNotMatch(cfg, /thresholds/);
  assert.match(cfg, /exclude: \[[^\]]*src\/\*\*\/\*\.test\.\*/);
});
