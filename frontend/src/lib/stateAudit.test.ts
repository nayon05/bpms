// Static audit of the "every data view has loading / empty / error / unauthorized / stale states" rule (frontend plan, section 5).
// It reads the source files; nothing is rendered. A query result is considered handled when the file hands it to QueryState (or to
// a component that does, via `query={name}`), or inspects its failure (`name.isError` / `name.error`), or carries an explicit
// `// state-audit: name - reason` note for the rare case where silence is correct.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";

const SRC = join(import.meta.dirname, "..");

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    return statSync(full).isDirectory() ? walk(full) : [full];
  });
}

const featureFiles = walk(join(SRC, "features")).filter((f) => f.endsWith(".tsx") && !f.endsWith(".test.tsx"));
const text = (f: string) => readFileSync(f, "utf8");
const rel = (f: string) => relative(SRC, f).split("\\").join("/");

/** Every `const name = useQuery(` in a file, with the 1-based line it starts on. */
export function queryVariables(source: string): { name: string; line: number }[] {
  const out: { name: string; line: number }[] = [];
  source.split("\n").forEach((line, i) => {
    const m = /\bconst\s+(\w+)\s*=\s*useQuery\(/.exec(line);
    if (m?.[1]) out.push({ name: m[1], line: i + 1 });
  });
  return out;
}

export function isHandled(source: string, name: string): boolean {
  const esc = name.replace(/[$]/g, "\\$");
  return (
    new RegExp(`query=\\{${esc}\\}`).test(source) ||
    new RegExp(`\\b${esc}\\.(isError|error)\\b`).test(source) ||
    new RegExp(`state-audit:\\s*${esc}\\b`).test(source)
  );
}

test("every useQuery result in a feature file is rendered through QueryState or has its failure handled", () => {
  const problems: string[] = [];
  let checked = 0;
  for (const file of featureFiles) {
    const source = text(file);
    for (const { name, line } of queryVariables(source)) {
      checked += 1;
      if (!isHandled(source, name)) problems.push(`${rel(file)}:${line}  ${name} is fetched but its error/empty state is never handled`);
    }
  }
  assert.ok(checked >= 15, `the audit only found ${checked} queries; the pattern is probably stale`);
  assert.deepEqual(problems, []);
});

test("the audit itself can tell a handled query from an unhandled one", () => {
  const bad = "const a = useQuery({ queryKey: [1] });\nreturn <p>{a.data?.x}</p>;";
  assert.deepEqual(queryVariables(bad), [{ name: "a", line: 1 }]);
  assert.equal(isHandled(bad, "a"), false);
  assert.equal(isHandled(`${bad}\n<QueryState query={a}>x</QueryState>`, "a"), true);
  assert.equal(isHandled(`${bad}\n{a.isError && <Alert/>}`, "a"), true);
  assert.equal(isHandled(`${bad}\n// state-audit: a - purely decorative`, "a"), true);
  assert.equal(isHandled(`${bad}\n<QueryState query={ab}>x</QueryState>`, "a"), false);                  // a different variable does not count
  assert.equal(isHandled(`${bad}\n// state-audit: abc - nope`, "a"), false);
});

test("QueryState keeps all five states: loading, empty, error, unauthorized and stale", () => {
  const src = text(join(SRC, "components/feedback/QueryState.tsx"));
  assert.match(src, /isPending/);                                                       // loading
  assert.match(src, /if \(isPending\) \{[\s\S]*?role="status" aria-live="polite"[\s\S]*?Loading/);   // the loading state is announced politely
  assert.match(src, /isFetching && !isError && <p[^>]*role="status"[^>]*>Refreshing/);              // so is a background refresh
  assert.match(src, /isEmpty/);                                                          // empty
  assert.match(src, /emptyMessage/);
  assert.match(src, /isError && data === undefined/);                                   // error with nothing to show
  assert.match(src, /err\.status === 401 \|\| err\.status === 403/);                    // unauthorized
  assert.match(src, /do not have access/);
  assert.match(src, /err\.status === 404/);                                              // cross-PBS access is a 404: "not found", never "forbidden"
  assert.match(src, /Showing the last loaded data/);                                    // stale: refresh failed but there is cached data
  assert.match(src, /requestId/);                                                        // the support reference is shown
  assert.match(src, /Try again/);
});

test("pages that load data do so through the shared hooks, not through raw fetch calls", () => {
  const offenders = featureFiles.filter((f) => /\bfetch\(/.test(text(f)) || /\bXMLHttpRequest\b/.test(text(f))).map(rel);
  assert.deepEqual(offenders, []);                                                       // raw fetches would bypass auth, refresh and the error envelope
});

test("no feature file injects raw HTML or stores credentials in browser storage", () => {
  const offenders = featureFiles.filter((f) => /dangerouslySetInnerHTML|localStorage|sessionStorage/.test(text(f))).map(rel);
  assert.deepEqual(offenders, []);
});
