// Fetch-based HTTP client: bearer auth, one refresh attempt on 401 (single flight), error-envelope parsing.
// B4: the access token lives in memory only; the refresh token is an HttpOnly cookie this code can neither read nor
// write. Requests to the cookie endpoints (`cookie: true`) send the CSRF header and include same-origin credentials;
// every other request omits credentials. Refreshes are serialised across tabs (authSync.ts).
// A network failure NEVER logs the user out: only a definitive refusal from the refresh endpoint does.
import { AUTH_CSRF } from "../contract/generated.ts";
import { buildQuery, type QueryValue } from "../lib/query.ts";
import { LOCK_TIMEOUT, createCrossTabAuth, type CrossTabAuth } from "./authSync.ts";
import type { TokenResponse } from "./types.ts";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly details: unknown;
  constructor(status: number, code: string, message: string, requestId: string | null = null, details: unknown = undefined) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

/** The ACCESS token only (memory). There is deliberately no place for a refresh token in JavaScript. */
export interface TokenStore {
  getAccess(): string | null;
  setAccess(token: string | null): void;
}

export function memoryTokenStore(): TokenStore {
  let access: string | null = null;
  return {
    getAccess: () => access,
    setAccess: (t) => { access = t; },
  };
}

export interface HttpOptions {
  baseUrl: string;
  tokens: TokenStore;
  fetchImpl?: typeof fetch;
  onAuthLost?: () => void;
  /** Cross-tab refresh lock (default: none, i.e. single flight within this client only). */
  crossTab?: CrossTabAuth;
  /** A refresh that has not answered by then counts as unreachable (it must never hold the cross-tab lock forever). */
  refreshTimeoutMs?: number;
}

export interface RequestOptions {
  query?: Record<string, QueryValue>;
  body?: unknown;
  auth?: boolean;
  signal?: AbortSignal;
  /** Accept header; JSON unless a binary download asks otherwise. */
  accept?: string;
  /** B4 cookie endpoint: send the CSRF header and same-origin credentials (the browser attaches the HttpOnly cookie). */
  cookie?: boolean;
}

export interface Http {
  request<T>(method: string, path: string, opts?: RequestOptions): Promise<T>;
  /** GET a file (xlsx/pdf). Same auth, single refresh and error mapping as `request`. */
  download(path: string, opts?: RequestOptions): Promise<DownloadedFile>;
  setSession(tokens: TokenResponse): void;
  clearSession(): void;
}

export interface DownloadedFile { blob: Blob; filename: string | null }

/** The file name from a Content-Disposition header, or null. Only a plain quoted/bare filename is honoured. */
export function filenameFromDisposition(header: string | null): string | null {
  const m = header ? /filename="?([^";]+)"?/i.exec(header) : null;
  const name = m?.[1]?.trim() ?? "";
  return name && !/[\\/]/.test(name) ? name : null;
}

type RefreshOutcome = "ok" | "denied" | "unreachable";

async function parseError(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON error body */
  }
  const env = (body as { error?: { code?: string; message?: string; request_id?: string | null; details?: unknown } } | null)?.error;
  if (env && typeof env.message === "string") {
    return new ApiError(res.status, env.code ?? "error", env.message, env.request_id ?? null, env.details);
  }
  return new ApiError(res.status, "http_error", res.statusText || `Request failed (${res.status})`);
}

export function createHttp(opts: HttpOptions): Http {
  const doFetch: typeof fetch = opts.fetchImpl ?? ((...args) => fetch(...args));
  const base = opts.baseUrl.replace(/\/+$/, "");
  let refreshing: Promise<RefreshOutcome> | null = null;
  const crossTab = opts.crossTab ?? createCrossTabAuth();
  const refreshTimeoutMs = opts.refreshTimeoutMs ?? 10_000;

  function setSession(t: TokenResponse): void {
    opts.tokens.setAccess(t.access_token);
  }
  function clearSession(): void {
    opts.tokens.setAccess(null);
  }

  async function send(method: string, path: string, o: RequestOptions, withAuth: boolean): Promise<Response> {
    const headers: Record<string, string> = { Accept: o.accept ?? "application/json" };
    if (o.body !== undefined) headers["Content-Type"] = "application/json";
    const token = opts.tokens.getAccess();
    if (withAuth && token) headers["Authorization"] = `Bearer ${token}`;
    if (o.cookie) headers[AUTH_CSRF.header] = AUTH_CSRF.value;
    try {
      const init: RequestInit = { method, headers, credentials: o.cookie ? "same-origin" : "omit" };
      if (o.body !== undefined) init.body = JSON.stringify(o.body);
      if (o.signal) init.signal = o.signal;
      return await doFetch(`${base}${path}${buildQuery(o.query)}`, init);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") throw err;
      throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
    }
  }

  async function refreshUnderLock(): Promise<RefreshOutcome> {
    // The cookie is sent by the browser; this request carries no token of its own and no stale access token.
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), refreshTimeoutMs);
    try {
      const res = await send("POST", "/auth/refresh", { cookie: true, signal: ctrl.signal }, false);
      if (res.ok) {
        setSession((await res.json()) as TokenResponse);
        return "ok";
      }
      return res.status >= 500 ? "unreachable" : "denied";
    } finally {
      clearTimeout(timer);
    }
  }

  function refreshOnce(): Promise<RefreshOutcome> {
    // Concurrent 401s in this tab share ONE refresh; other tabs wait on the cross-tab lock (tokens rotate: an overlapping
    // second refresh would present a rotated token and be treated as reuse).
    if (refreshing) return refreshing;
    refreshing = (async (): Promise<RefreshOutcome> => {
      try {
        const outcome = await crossTab.withRefreshLock(refreshUnderLock);
        return outcome === LOCK_TIMEOUT ? "unreachable" : outcome;
      } catch {
        return "unreachable";
      } finally {
        refreshing = null;
      }
    })();
    return refreshing;
  }

  async function execute(method: string, path: string, o: RequestOptions): Promise<Response> {
    const withAuth = o.auth !== false;
    let res = await send(method, path, o, withAuth);
    if (res.status === 401 && withAuth) {
      const outcome = await refreshOnce();
      if (outcome === "ok") {
        res = await send(method, path, o, true);
      } else if (outcome === "unreachable") {
        throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
      } else {
        clearSession();
        opts.onAuthLost?.();
      }
    }
    if (!res.ok) throw await parseError(res);
    return res;
  }

  async function request<T>(method: string, path: string, o: RequestOptions = {}): Promise<T> {
    const res = await execute(method, path, o);
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  }

  async function download(path: string, o: RequestOptions = {}): Promise<DownloadedFile> {
    const res = await execute("GET", path, { ...o, accept: "*/*" });
    return { blob: await res.blob(), filename: filenameFromDisposition(res.headers.get("Content-Disposition")) };
  }

  return { request, download, setSession, clearSession };
}
