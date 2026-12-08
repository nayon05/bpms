// Fetch-based HTTP client: bearer auth, one refresh attempt on 401 (single flight), error-envelope parsing.
// The access token lives in memory only; the refresh token is kept by the injected TokenStore (see src/auth).
// A network failure NEVER logs the user out: only a definitive 401 from the refresh endpoint does.
import { buildQuery, type QueryValue } from "../lib/query.ts";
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

export interface TokenStore {
  getAccess(): string | null;
  setAccess(token: string | null): void;
  getRefresh(): string | null;
  setRefresh(token: string | null): void;
}

export function memoryTokenStore(): TokenStore {
  let access: string | null = null;
  let refresh: string | null = null;
  return {
    getAccess: () => access,
    setAccess: (t) => { access = t; },
    getRefresh: () => refresh,
    setRefresh: (t) => { refresh = t; },
  };
}

export interface HttpOptions {
  baseUrl: string;
  tokens: TokenStore;
  fetchImpl?: typeof fetch;
  onAuthLost?: () => void;
}

export interface RequestOptions {
  query?: Record<string, QueryValue>;
  body?: unknown;
  auth?: boolean;
  signal?: AbortSignal;
  /** Accept header; JSON unless a binary download asks otherwise. */
  accept?: string;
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

  function setSession(t: TokenResponse): void {
    opts.tokens.setAccess(t.access_token);
    opts.tokens.setRefresh(t.refresh_token);
  }
  function clearSession(): void {
    opts.tokens.setAccess(null);
    opts.tokens.setRefresh(null);
  }

  async function send(method: string, path: string, o: RequestOptions, withAuth: boolean): Promise<Response> {
    const headers: Record<string, string> = { Accept: o.accept ?? "application/json" };
    if (o.body !== undefined) headers["Content-Type"] = "application/json";
    const token = opts.tokens.getAccess();
    if (withAuth && token) headers["Authorization"] = `Bearer ${token}`;
    try {
      const init: RequestInit = { method, headers };
      if (o.body !== undefined) init.body = JSON.stringify(o.body);
      if (o.signal) init.signal = o.signal;
      return await doFetch(`${base}${path}${buildQuery(o.query)}`, init);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") throw err;
      throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection and try again.");
    }
  }

  function refreshOnce(): Promise<RefreshOutcome> {
    if (refreshing) return refreshing; // concurrent 401s share ONE refresh (tokens rotate: a second call would be treated as reuse)
    const refreshToken = opts.tokens.getRefresh();
    if (!refreshToken) return Promise.resolve("denied");
    refreshing = (async (): Promise<RefreshOutcome> => {
      try {
        const res = await send("POST", "/auth/refresh", { body: { refresh_token: refreshToken } }, false);
        if (res.ok) {
          setSession((await res.json()) as TokenResponse);
          return "ok";
        }
        return res.status >= 500 ? "unreachable" : "denied";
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
