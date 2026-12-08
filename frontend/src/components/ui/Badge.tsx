import type { ReactNode } from "react";

export type Tone = "neutral" | "good" | "warn" | "bad" | "info";
const tones: Record<Tone, string> = {
  neutral: "bg-slate-100 text-slate-800 border-slate-300",
  good: "bg-green-50 text-green-900 border-green-300",
  warn: "bg-amber-50 text-amber-900 border-amber-300",
  bad: "bg-red-50 text-red-900 border-red-300",
  info: "bg-blue-50 text-blue-900 border-blue-300",
};

/** Status is always conveyed by TEXT as well as colour. */
export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`inline-block rounded border px-2 py-0.5 text-xs font-medium ${tones[tone]}`}>{children}</span>;
}

export function statusTone(status: string): Tone {
  switch (status) {
    case "APPROVED": case "ACTIVE": case "SUCCEEDED": case "OK": case "COMPLETE": return "good";
    case "SUBMITTED": case "QUEUED": case "RUNNING": case "CANDIDATE": case "CORRECTED": return "info";
    case "DRAFT": case "PARTIAL": case "DEGRADED_COMPLETENESS": case "STALE_INPUT": case "ARCHIVED": return "warn";
    case "FAILED": case "REJECTED": case "MISSING": case "RETIRED": return "bad";
    default: return "neutral";
  }
}
