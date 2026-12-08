// A redirect target must be an in-app path. The sign-in page returns to the page that sent the person there, which
// it reads from router state; that value is not attacker-controlled today, but anything used as a navigation target
// is validated so it can never become another origin (the class of problem behind recent react-router advisories:
// backslashes and protocol-relative "//host" forms that browsers treat as a different site).
// A character-code loop instead of a regular expression: ESLint (no-control-regex) rejects control characters in regexes.
function hasControlChar(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code <= 0x1f || code === 0x7f) return true;
  }
  return false;
}

export function safeRedirect(target: unknown, fallback = "/"): string {
  if (typeof target !== "string") return fallback;
  if (!target.startsWith("/")) return fallback; // relative, absolute URLs, "javascript:", "http:", "mailto:" ...
  if (target.startsWith("//")) return fallback; // protocol-relative: //evil.example
  if (target.includes("\\")) return fallback; // "/\evil.example" is read as "//evil.example" by browsers
  if (hasControlChar(target)) return fallback; // tabs/newlines are stripped by browsers: "/\t/evil.example" -> "//evil.example"
  return target;
}
