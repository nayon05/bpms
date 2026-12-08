// Preview of what a feeder reassignment will do. Mirrors backend/app/features/network_assignments/planning.py
// (inclusive date ranges; NULL end = open-ended). The server remains the authority; this only explains the effect.
import { addDays } from "./dates.ts";

export interface AssignmentLike { id: number; pbs_id: number; effective_from: string; effective_to: string | null }

export type ReassignPreview =
  | { ok: true; truncate: { id: number; newEnd: string } | null; created: { from: string; to: string | null } }
  | { ok: false; error: string };

export function rangesOverlap(f1: string, t1: string | null, f2: string, t2: string | null): boolean {
  return (t1 === null || f2 <= t1) && (t2 === null || f1 <= t2);
}

function covers(a: AssignmentLike, day: string): boolean {
  return a.effective_from <= day && (a.effective_to === null || day <= a.effective_to);
}

export function previewReassignment(existing: readonly AssignmentLike[], newPbsId: number, newFrom: string, newTo: string | null): ReassignPreview {
  if (newTo !== null && newTo < newFrom) return { ok: false, error: "effective_to must not be before effective_from" };
  const current = existing.find((a) => covers(a, newFrom)) ?? null;
  let truncate: { id: number; newEnd: string } | null = null;
  if (current) {
    if (current.pbs_id === newPbsId) return { ok: false, error: "Feeder is already assigned to this PBS on that date" };
    if (current.effective_from >= newFrom) return { ok: false, error: "An assignment already starts on or after that date; correct it instead of reassigning" };
    truncate = { id: current.id, newEnd: addDays(newFrom, -1) };
  }
  for (const other of existing) {
    if (other === current) continue;
    if (rangesOverlap(newFrom, newTo, other.effective_from, other.effective_to)) {
      return { ok: false, error: "The new period would overlap another assignment of this feeder" };
    }
  }
  return { ok: true, truncate, created: { from: newFrom, to: newTo } };
}
