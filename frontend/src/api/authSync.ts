// B4: coordination between tabs of the same browser, which now share ONE HttpOnly refresh cookie.
//
// Refresh: every tab may find its access token expired at the same moment. Refresh tokens rotate and the server treats a
// second use of a rotated token as theft (the whole session is revoked), so refreshes must never overlap across tabs.
// They run one at a time under an exclusive Web Lock: the next tab then sends the cookie the previous refresh just
// rotated, so nobody presents a dead token. A lock held by a tab that closes or crashes is released by the browser; a
// lock that cannot be obtained within `lockTimeoutMs` gives up ("lock_timeout") instead of waiting forever.
// Sign-in and sign-out are announced on a BroadcastChannel so every tab ends up in the same state.
// Nothing secret is ever shared: the refresh token is HttpOnly (unreadable here) and access tokens are not broadcast.
// Without Web Locks the refresh is single-flight per tab only; the server's reuse detection still protects the session.

export const LOCK_TIMEOUT = "lock_timeout" as const;
export type LockTimeout = typeof LOCK_TIMEOUT;

export type AuthEvent = { type: "signed-in" } | { type: "signed-out" } | { type: "session-expired" };

export interface CrossTabAuth {
  /** Runs `fn` while no other tab is refreshing; resolves LOCK_TIMEOUT if the lock is not obtained in time. */
  withRefreshLock<T>(fn: () => Promise<T>): Promise<T | LockTimeout>;
  /** Tells the OTHER tabs (a tab never receives its own messages). */
  announce(event: AuthEvent): void;
  /** Returns an unsubscribe function. */
  subscribe(listener: (event: AuthEvent) => void): () => void;
  close(): void;
}

export const REFRESH_LOCK_NAME = "bpms-auth-refresh";
export const AUTH_CHANNEL_NAME = "bpms-auth";
const EVENT_TYPES = new Set<AuthEvent["type"]>(["signed-in", "signed-out", "session-expired"]);

interface LockManagerLike {
  request<T>(name: string, options: { mode: "exclusive"; signal: AbortSignal }, callback: () => Promise<T>): Promise<T>;
}
interface ChannelLike {
  postMessage(message: unknown): void;
  addEventListener(type: "message", listener: (e: { data: unknown }) => void): void;
  removeEventListener(type: "message", listener: (e: { data: unknown }) => void): void;
  close(): void;
}

export interface CrossTabDeps {
  locks?: LockManagerLike | null;
  /** Opens a channel to the other tabs (null = none). Opened while someone listens, closed when the last one leaves, so a
   *  React StrictMode unmount/remount (or a provider that remounts) reopens it instead of leaving it closed for good. */
  openChannel?: (() => ChannelLike | null) | null;
  lockTimeoutMs?: number;
}

/** Messages from other tabs are data, never trusted: only the three known shapes are passed on. */
export function parseAuthEvent(data: unknown): AuthEvent | null {
  const type = (data as { type?: unknown } | null)?.type;
  return typeof type === "string" && EVENT_TYPES.has(type as AuthEvent["type"]) ? { type: type as AuthEvent["type"] } : null;
}

export function createCrossTabAuth(deps: CrossTabDeps = {}): CrossTabAuth {
  const locks = deps.locks ?? null;
  const openChannel = deps.openChannel ?? null;
  const timeoutMs = deps.lockTimeoutMs ?? 15_000;
  const listeners = new Set<(e: AuthEvent) => void>();
  let channel: ChannelLike | null = null;
  const onMessage = (e: { data: unknown }) => {
    const event = parseAuthEvent(e.data);
    if (event) for (const l of listeners) l(event);
  };
  const safeOpen = (): ChannelLike | null => {
    try { return openChannel?.() ?? null; } catch { return null; }
  };
  const safeClose = (c: ChannelLike | null) => {
    try { c?.removeEventListener("message", onMessage); c?.close(); } catch { /* already closed */ }
  };

  return {
    async withRefreshLock<T>(fn: () => Promise<T>): Promise<T | LockTimeout> {
      if (!locks) return fn();
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), timeoutMs);
      let granted = false;
      try {
        return await locks.request(REFRESH_LOCK_NAME, { mode: "exclusive", signal: ctrl.signal }, async () => {
          granted = true;
          clearTimeout(timer);
          return fn();
        });
      } catch (err) {
        if (!granted && ctrl.signal.aborted) return LOCK_TIMEOUT;
        throw err;
      } finally {
        clearTimeout(timer);
      }
    },
    announce(event) {
      // Nobody listening in this tab: use a short-lived channel (a message posted before close() is still delivered).
      const c = channel ?? safeOpen();
      try { c?.postMessage({ type: event.type }); } catch { /* a closed channel must never break sign-in/out */ }
      if (c !== channel) safeClose(c);
    },
    subscribe(listener) {
      listeners.add(listener);
      if (!channel) {
        channel = safeOpen();
        channel?.addEventListener("message", onMessage);
      }
      return () => {
        listeners.delete(listener);
        if (listeners.size === 0) { safeClose(channel); channel = null; }
      };
    },
    close() {
      listeners.clear();
      safeClose(channel);
      channel = null;
    },
  };
}

/** The real browser objects when they exist (jsdom and old browsers lack them: coordination then degrades safely). */
export function browserCrossTabAuth(): CrossTabAuth {
  const nav = typeof navigator === "undefined" ? undefined : (navigator as Navigator & { locks?: LockManagerLike });
  const locks = nav?.locks && typeof nav.locks.request === "function" ? nav.locks : null;
  const openChannel = typeof BroadcastChannel === "function"
    ? () => new BroadcastChannel(AUTH_CHANNEL_NAME) as unknown as ChannelLike
    : null;
  return createCrossTabAuth({ locks, openChannel });
}
