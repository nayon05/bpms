export type QueryValue = string | number | boolean | null | undefined | readonly (string | number)[];

/** Build '?a=1&b=2'. Skips null/undefined/empty strings/empty arrays; arrays become repeated keys. */
export function buildQuery(params: Record<string, QueryValue> | undefined): string {
  if (!params) return "";
  const out = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") continue;
    if (Array.isArray(value)) {
      for (const v of value) out.append(key, String(v));
    } else {
      out.append(key, String(value));
    }
  }
  const s = out.toString();
  return s ? `?${s}` : "";
}
