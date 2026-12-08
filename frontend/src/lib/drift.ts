// Presentation of the server's advisory drift findings (backend app/ml/drift.py). Pure: no React.
// Only a finding with severity "warning" can ever raise an alert; everything else (including a severity this code has never seen) is a quiet
// note, so an unexpected server value can never escalate into a scary banner.

export interface DriftFindingLike {
  code: string;
  severity: string;
  model_version_id: number;
  message: string;
}

const TITLES: Record<string, string> = {
  WAPE_ABOVE_TRAINING_RANGE: "Error above the training range",
  BIAS_SHIFT: "Bias has shifted",
  INTERVAL_COVERAGE_LOW: "Interval coverage is low",
  INSUFFICIENT_LIVE_DATA: "Not enough live data",
  NO_TRAINING_RANGE: "No training range to compare with",
  NO_TRAINING_BASELINE: "No training evaluation stored",
};

export function driftTitle(code: string): string {
  return TITLES[code] ?? "Observation";
}

export function splitDrift<T extends DriftFindingLike>(findings: readonly T[] | null | undefined): { warnings: T[]; notes: T[] } {
  const warnings: T[] = [];
  const notes: T[] = [];
  for (const f of findings ?? []) (f.severity === "warning" ? warnings : notes).push(f);
  return { warnings, notes };
}

export function driftLine(f: Pick<DriftFindingLike, "model_version_id" | "message">): string {
  return `Model #${f.model_version_id}: ${f.message}`;
}
