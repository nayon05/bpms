// Pure helpers for the Training runs screen: request-form parsing (bounds mirror the backend's TrainingRequest /
// EvalOverrides), polling decisions, and plain-language run outcomes. No React; verified by node:test.
import type { TrainingRun } from "../api/types.ts";
import { LIMITS, MODEL_NAMES } from "../contract/generated.ts";
import { addDays, inclusiveDays, isValidDay, todayInTz } from "./dates.ts";
import { parseHorizons } from "./promotion.ts";

const DASH = "\u2014";

// ---------------------------------------------------------------- polling

export function isRunOpen(status: string): boolean {
  return status === "QUEUED" || status === "RUNNING";
}

/** refetchInterval for the run list: poll only while some run can still change. */
export function pollInterval(runs: readonly Pick<TrainingRun, "status">[] | undefined, ms = 5000): number | false {
  return runs !== undefined && runs.some((r) => isRunOpen(r.status)) ? ms : false;
}

// ---------------------------------------------------------------- request form

export interface AdvancedForm {
  max_folds: string;
  min_train_days: string;
  test_days: string;
  step_days: string;
  min_train_rows: string;
  horizons: string;
}
export interface TrainingForm {
  target_definition_id: string;
  /** GF: what the model forecasts; FEEDER is offered to all-PBS accounts only (the server enforces it). Default PBS. */
  subject?: "PBS" | "FEEDER";
  pbs_id: string;
  feeder_id?: string;
  model_name: string;
  date_from: string;
  date_to: string;
  advanced: AdvancedForm;
}
export interface TrainingBody {
  target_definition_id: number;
  /** GF: exactly one of pbs_id / feeder_id. */
  pbs_id?: number;
  feeder_id?: number;
  model_name: (typeof MODEL_NAMES)[number];
  date_from?: string;
  date_to?: string;
  eval_overrides?: Partial<Record<Exclude<keyof AdvancedForm, "horizons">, number>> & { horizons?: number[] };
}
export type TrainingFormErrors = Partial<Record<"target_definition_id" | "pbs_id" | "feeder_id" | "model_name" | "date_from" | "date_to" | keyof AdvancedForm, string>>;
export type TrainingParse = { ok: true; value: TrainingBody } | { ok: false; errors: TrainingFormErrors };

export const EMPTY_TRAINING_FORM: TrainingForm = {
  target_definition_id: "", subject: "PBS", pbs_id: "", feeder_id: "", model_name: "hist_gbr", date_from: "", date_to: "",
  advanced: { max_folds: "", min_train_days: "", test_days: "", step_days: "", min_train_rows: "", horizons: "" },
};

/** Bounds of EvalOverrides in api_schemas.py. */
export const OVERRIDE_BOUNDS = {
  max_folds: { min: 1, max: 20 },
  min_train_days: { min: 14, max: 400 },
  test_days: { min: 1, max: 30 },
  step_days: { min: 1, max: 30 },
  min_train_rows: { min: 100, max: 100_000 },
} as const;

function requiredId(text: string): number | string {
  const t = text.trim();
  if (t === "") return "Required";
  if (!/^\d+$/.test(t) || Number(t) < 1) return "Choose a value from the list";
  return Number(t);
}

function optionalInt(text: string, min: number, max: number): number | string | undefined {
  const t = text.trim();
  if (t === "") return undefined;                       // blank = use the server default (unlike promotion criteria)
  if (!/^\d+$/.test(t)) return "Enter a whole number";
  const n = Number(t);
  if (n < min) return `Must be at least ${min}`;
  if (n > max) return `Must be at most ${max}`;
  return n;
}

/**
 * Validate the request form. `today` is the business date; the server uses the TARGET's timezone and stays the
 * authority (it rejects a window ending in the future or longer than the limit).
 */
export function parseTrainingForm(f: TrainingForm, today: string = todayInTz()): TrainingParse {
  const errors: TrainingFormErrors = {};
  const target = requiredId(f.target_definition_id);
  const feederSubject = f.subject === "FEEDER";
  const subjectId = requiredId(feederSubject ? (f.feeder_id ?? "") : f.pbs_id);
  if (typeof target === "string") errors.target_definition_id = target;
  if (typeof subjectId === "string") errors[feederSubject ? "feeder_id" : "pbs_id"] = subjectId;
  if (!(MODEL_NAMES as readonly string[]).includes(f.model_name)) errors.model_name = "Choose a model";

  const from = f.date_from.trim();
  const to = f.date_to.trim();
  if (from !== "" && !isValidDay(from)) errors.date_from = "Enter a valid date";
  if (to !== "" && !isValidDay(to)) errors.date_to = "Enter a valid date";
  if (!errors.date_from && !errors.date_to) {
    const effectiveTo = to !== "" ? to : addDays(today, -1);       // server default: yesterday
    if (to !== "" && to > today) errors.date_to = "The window cannot end in the future";
    if (from !== "") {
      if (from > effectiveTo) errors.date_from = "The start date must not be after the end date";
      else if (inclusiveDays(from, effectiveTo) > LIMITS.trainWindowMaxDays) {
        errors.date_from = `At most ${LIMITS.trainWindowMaxDays} days are allowed (selected ${inclusiveDays(from, effectiveTo)})`;
      }
    }
  }

  const overrides: NonNullable<TrainingBody["eval_overrides"]> = {};
  for (const key of Object.keys(OVERRIDE_BOUNDS) as (keyof typeof OVERRIDE_BOUNDS)[]) {
    const { min, max } = OVERRIDE_BOUNDS[key];
    const v = optionalInt(f.advanced[key], min, max);
    if (typeof v === "string") errors[key] = v;
    else if (v !== undefined) overrides[key] = v;
  }
  if (f.advanced.horizons.trim() !== "") {
    const h = parseHorizons(f.advanced.horizons);
    if (typeof h === "string") errors.horizons = h;
    else overrides.horizons = h;
  }

  if (Object.keys(errors).length > 0) return { ok: false, errors };
  const body: TrainingBody = { target_definition_id: target as number, model_name: f.model_name as TrainingBody["model_name"] };
  if (feederSubject) body.feeder_id = subjectId as number;
  else body.pbs_id = subjectId as number;
  if (from !== "") body.date_from = from;
  if (to !== "") body.date_to = to;
  if (Object.keys(overrides).length > 0) body.eval_overrides = overrides;
  return { ok: true, value: body };
}

// ---------------------------------------------------------------- server conflicts

export type TrainingConflictKind = "ALREADY_OPEN" | "TARGET_NOT_APPROVED";
export interface TrainingConflict { kind: TrainingConflictKind; text: string }

/** Friendlier wording for the two expected 409s of POST /training-runs (messages from db_errors.py and ml/gate.py). */
export function describeTrainingConflict(message: string): TrainingConflict | null {
  if (/already queued or running/i.test(message)) {
    return { kind: "ALREADY_OPEN", text: "A training run for this target and feeder is already waiting or running. Wait for it to finish before requesting another." };
  }
  if (/requires (an )?APPROVED|lacks approval metadata|has no eligible statuses|is invalid:/i.test(message)) {
    return { kind: "TARGET_NOT_APPROVED", text: `Training is blocked: ${message}. A target definition must be approved before any model can be trained on it.` };
  }
  return null;
}

// ---------------------------------------------------------------- run presentation

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return DASH;
  const total = Math.round(ms / 1000);
  if (total < 60) return `${total} s`;
  const m = Math.floor(total / 60);
  const s = total % 60;
  if (m < 60) return s === 0 ? `${m} min` : `${m} min ${s} s`;
  const h = Math.floor(m / 60);
  return `${h} h ${m % 60} min`;
}

export function runDuration(run: Pick<TrainingRun, "started_at" | "finished_at">): string {
  if (!run.started_at || !run.finished_at) return DASH;
  return formatDuration(new Date(run.finished_at).getTime() - new Date(run.started_at).getTime());
}

export function runOutcome(run: Pick<TrainingRun, "status" | "error" | "model_version_id">): string {
  switch (run.status) {
    case "QUEUED": return "Waiting for a worker";
    case "RUNNING": return "Training and evaluating";
    case "SUCCEEDED":
      return run.model_version_id !== null ? `Candidate model #${run.model_version_id} created; it still has to be promoted` : "Finished without creating a model";
    case "FAILED": return run.error && run.error.trim() !== "" ? run.error : "Failed (no error text recorded)";
    default: return DASH;
  }
}

// ---------------------------------------------------------------- GF: model / run subject

/** "PBS-1 Name" for a PBS subject, "Feeder F-1 Name" for a feeder subject (GF); falls back to the id when the name is unknown. */
export function subjectLabel(
  r: { pbs_id: number | null; feeder_id?: number | null },
  pbsNames: ReadonlyMap<number, string>,
  feederNames: ReadonlyMap<number, string>,
): string {
  if (r.feeder_id !== null && r.feeder_id !== undefined) return `Feeder ${feederNames.get(r.feeder_id) ?? `#${r.feeder_id}`}`;
  if (r.pbs_id !== null) return pbsNames.get(r.pbs_id) ?? `PBS ${r.pbs_id}`;
  return "—";
}
