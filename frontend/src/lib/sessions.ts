// B7: presentation helpers for the signed-in-devices list. Pure; no tokens ever pass through here.
import type { SessionInfo } from "../api/types.ts";

/** A short "Browser on OS" label from a User-Agent string. Best effort: unknown strings say so rather than guess. */
export function describeUserAgent(ua: string | null | undefined): string {
  if (!ua || !ua.trim()) return "Unknown device";
  const browser = /Edg(e|A|iOS)?\//.test(ua) ? "Edge"
    : /OPR\/|Opera/.test(ua) ? "Opera"
    : /Firefox\/|FxiOS\//.test(ua) ? "Firefox"
    : /Chrome\/|CriOS\//.test(ua) ? "Chrome"
    : /Safari\//.test(ua) ? "Safari"
    : null;
  const os = /Windows/.test(ua) ? "Windows"
    : /Android/.test(ua) ? "Android"
    : /iPhone|iPad|iPod/.test(ua) ? "iOS"
    : /Mac OS X|Macintosh/.test(ua) ? "macOS"
    : /Linux|X11/.test(ua) ? "Linux"
    : null;
  if (browser && os) return `${browser} on ${os}`;
  return browser ?? os ?? "Unknown device";
}

export interface SessionRow extends SessionInfo { current: boolean }

/** This browser's session first, then the most recently active. Never mutates the input. */
export function arrangeSessions(sessions: readonly SessionInfo[], currentId: string | null | undefined): SessionRow[] {
  return sessions
    .map((s) => ({ ...s, current: currentId != null && s.id === currentId }))
    .sort((a, b) => Number(b.current) - Number(a.current) || Date.parse(b.last_active_at) - Date.parse(a.last_active_at));
}

export function otherSessionCount(rows: readonly SessionRow[]): number {
  return rows.filter((r) => !r.current).length;
}
