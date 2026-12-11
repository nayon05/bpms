import assert from "node:assert/strict";
import { test } from "node:test";
import { readIdPreference, writeIdPreference, type PreferenceStore } from "./uiPreference.ts";

const memory = (): PreferenceStore & { data: Map<string, string> } => {
  const data = new Map<string, string>();
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => { data.set(k, v); }, removeItem: (k) => { data.delete(k); } };
};

test("only positive integer ids are remembered and read back", () => {
  const s = memory();
  writeIdPreference("k", 7, s);
  assert.equal(readIdPreference("k", s), 7);
  writeIdPreference("k", null, s);
  assert.equal(readIdPreference("k", s), null);
  for (const bad of [0, -1, 1.5, Number.NaN]) assert.throws(() => writeIdPreference("k", bad, s));
  s.data.set("k", "token-abc");                                   // whatever else is found there is ignored
  assert.equal(readIdPreference("k", s), null);
});

test("missing or refusing storage means not remembered, never an error", () => {
  assert.equal(readIdPreference("k", null), null);
  writeIdPreference("k", 3, null);
  const refusing: PreferenceStore = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); }, removeItem: () => { throw new Error("denied"); } };
  assert.equal(readIdPreference("k", refusing), null);
  writeIdPreference("k", 3, refusing);
});
