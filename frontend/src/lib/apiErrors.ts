// Turn API errors into things a form can show. Pure: depends only on the ApiError shape.
export interface ErrorLike {
  status: number;
  code: string;
  message: string;
  details?: unknown;
}

export function isErrorLike(e: unknown): e is ErrorLike {
  return typeof e === "object" && e !== null && typeof (e as ErrorLike).status === "number" && typeof (e as ErrorLike).message === "string";
}

const NOISE = new Set(["body", "query", "path", "header"]);

/**
 * Map FastAPI-style validation details [{loc:['body','latitude'], msg:'...'}] to {latitude: '...'}.
 * Several messages for one field are joined. Errors without a usable field go under '_form'.
 */
export function fieldErrorsFromDetails(details: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (!Array.isArray(details)) return out;
  for (const d of details) {
    const item = d as { loc?: unknown; msg?: unknown };
    if (typeof item?.msg !== "string") continue;
    const parts = Array.isArray(item.loc) ? item.loc.filter((p) => !NOISE.has(String(p))) : [];
    const key = parts.length > 0 ? String(parts[0]) : "_form";
    out[key] = out[key] ? `${out[key]}; ${item.msg}` : item.msg;
  }
  return out;
}

export type FailureKind = "validation" | "conflict" | "forbidden" | "not_found" | "auth" | "rate_limited" | "network" | "server" | "unknown";

export function classify(e: unknown): FailureKind {
  if (!isErrorLike(e)) return "unknown";
  switch (true) {
    case e.status === 0: return "network";
    case e.status === 401: return "auth";
    case e.status === 403: return "forbidden";
    case e.status === 404: return "not_found";
    case e.status === 409: return "conflict";
    case e.status === 422: return "validation";
    case e.status === 429: return "rate_limited";
    case e.status >= 500: return "server";
    default: return "unknown";
  }
}

/** One sentence for a banner/toast. The server's message is already written for humans; we only add context. */
export function describeError(e: unknown): string {
  if (!isErrorLike(e)) return "Something unexpected happened. Please try again.";
  switch (classify(e)) {
    case "network": return e.message;
    case "rate_limited": return "Too many attempts. Please wait a moment and try again.";
    case "forbidden": return "You do not have permission to do that.";
    case "server": return "The server had a problem. Please try again; if it continues, report the reference below.";
    default: return e.message;
  }
}
