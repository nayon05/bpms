import assert from "node:assert/strict";
import { test } from "node:test";
import { LOCK_TIMEOUT, createCrossTabAuth, parseAuthEvent, type AuthEvent } from "./authSync.ts";

/** A minimal exclusive lock manager shared by several "tabs" (honours AbortSignal while waiting, like navigator.locks). */
function fakeLocks() {
  let tail: Promise<void> = Promise.resolve();
  let held = 0;
  let maxHeld = 0;
  return {
    stats: () => ({ maxHeld }),
    request<T>(_name: string, opts: { mode: "exclusive"; signal: AbortSignal }, cb: () => Promise<T>): Promise<T> {
      const prev = tail;
      let release!: () => void;
      tail = new Promise<void>((r) => { release = r; });
      return new Promise<T>((resolve, reject) => {
        let aborted = false;
        opts.signal.addEventListener("abort", () => { aborted = true; release(); reject(new DOMException("aborted", "AbortError")); });
        void prev.then(async () => {
          if (aborted) return;
          held++; maxHeld = Math.max(maxHeld, held);
          try { resolve(await cb()); } catch (e) { reject(e); } finally { held--; release(); }
        });
      });
    },
  };
}

/** BroadcastChannel stand-in: a message reaches every OTHER channel of the same bus. */
function fakeBus() {
  const members: { listeners: Set<(e: { data: unknown }) => void> }[] = [];
  return () => {
    const me = { listeners: new Set<(e: { data: unknown }) => void>() };
    members.push(me);
    return {
      postMessage: (m: unknown) => { for (const o of members) if (o !== me) for (const l of o.listeners) l({ data: structuredClone(m) }); },
      addEventListener: (_t: "message", l: (e: { data: unknown }) => void) => { me.listeners.add(l); },
      removeEventListener: (_t: "message", l: (e: { data: unknown }) => void) => { me.listeners.delete(l); },
      close: () => { me.listeners.clear(); },
    };
  };
}

test("refreshes from several tabs never overlap, and each tab gets its own result", async () => {
  const locks = fakeLocks();
  const tabs = [1, 2, 3].map(() => createCrossTabAuth({ locks }));
  let running = 0;
  let overlap = false;
  const results = await Promise.all(tabs.map((t, i) => t.withRefreshLock(async () => {
    running++; if (running > 1) overlap = true;
    await new Promise((r) => setTimeout(r, 5));
    running--;
    return `tab${i}`;
  })));
  assert.deepEqual(results, ["tab0", "tab1", "tab2"]);
  assert.equal(overlap, false);
  assert.equal(locks.stats().maxHeld, 1);
});

test("a lock held too long gives up with lock_timeout instead of waiting forever, and the late callback never runs", async () => {
  const locks = fakeLocks();
  const a = createCrossTabAuth({ locks, lockTimeoutMs: 1_000 });
  const b = createCrossTabAuth({ locks, lockTimeoutMs: 20 });
  let release!: () => void;
  const holding = a.withRefreshLock(() => new Promise<string>((r) => { release = () => r("a"); }));
  let ranLate = false;
  assert.equal(await b.withRefreshLock(async () => { ranLate = true; return "b"; }), LOCK_TIMEOUT);
  release();
  assert.equal(await holding, "a");
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(ranLate, false);
});

test("an error inside the lock is passed on (not mistaken for a timeout) and the lock is released", async () => {
  const locks = fakeLocks();
  const t = createCrossTabAuth({ locks, lockTimeoutMs: 50 });
  await assert.rejects(t.withRefreshLock(async () => { throw new Error("boom"); }), /boom/);
  assert.equal(await t.withRefreshLock(async () => "next"), "next");
});

test("without Web Locks the function simply runs (degraded, still single-flight per tab in http.ts)", async () => {
  assert.equal(await createCrossTabAuth({ locks: null }).withRefreshLock(async () => 7), 7);
});

test("sign-out in one tab reaches every other tab, never the sender, and carries no token", async () => {
  const bus = fakeBus();
  const tabs = [0, 1, 2].map(() => createCrossTabAuth({ openChannel: bus }));
  const seen: [number, AuthEvent][] = [];
  tabs.forEach((t, i) => t.subscribe((e) => seen.push([i, e])));
  tabs[0]!.announce({ type: "signed-out" });
  assert.deepEqual(seen, [[1, { type: "signed-out" }], [2, { type: "signed-out" }]]);
});

test("unknown or malformed messages from the channel are ignored", () => {
  for (const bad of [null, 1, "signed-out", {}, { type: "become-admin" }, { type: 5 }]) assert.equal(parseAuthEvent(bad), null);
  assert.deepEqual(parseAuthEvent({ type: "session-expired", token: "x" }), { type: "session-expired" });
});

test("unsubscribe and close stop delivery", () => {
  const bus = fakeBus();
  const a = createCrossTabAuth({ openChannel: bus });
  const b = createCrossTabAuth({ openChannel: bus });
  let n = 0;
  const off = b.subscribe(() => { n++; });
  a.announce({ type: "signed-in" });
  off();
  a.announce({ type: "signed-in" });
  b.subscribe(() => { n++; });
  b.close();
  a.announce({ type: "signed-in" });
  assert.equal(n, 1);
});

test("unsubscribing the last listener and subscribing again (React StrictMode remount) reopens the channel", () => {
  const bus = fakeBus();
  const a = createCrossTabAuth({ openChannel: bus });
  const b = createCrossTabAuth({ openChannel: bus });
  const seen: string[] = [];
  b.subscribe(() => seen.push("first"))();                    // mount + simulated unmount
  b.subscribe((e) => seen.push(e.type));                        // remount
  a.announce({ type: "signed-out" });
  assert.deepEqual(seen, ["signed-out"]);
});
