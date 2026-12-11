import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { TrainingRun } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { Input, Select } from "../../components/ui/Input";
import { MODEL_NAMES } from "../../contract/generated";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { useFeeders } from "../../hooks/useLookups";
import { isErrorLike } from "../../lib/apiErrors";
import {
  describeTrainingConflict, EMPTY_TRAINING_FORM, OVERRIDE_BOUNDS, parseTrainingForm, type AdvancedForm, type TrainingForm, type TrainingFormErrors,
} from "../../lib/training";

const ADVANCED: { key: keyof AdvancedForm; label: string; hint: string }[] = [
  { key: "max_folds", label: "Maximum evaluation folds", hint: `${OVERRIDE_BOUNDS.max_folds.min} to ${OVERRIDE_BOUNDS.max_folds.max}` },
  { key: "min_train_days", label: "Minimum training days per fold", hint: `${OVERRIDE_BOUNDS.min_train_days.min} to ${OVERRIDE_BOUNDS.min_train_days.max}` },
  { key: "test_days", label: "Test days per fold", hint: `${OVERRIDE_BOUNDS.test_days.min} to ${OVERRIDE_BOUNDS.test_days.max}` },
  { key: "step_days", label: "Days between fold origins", hint: `${OVERRIDE_BOUNDS.step_days.min} to ${OVERRIDE_BOUNDS.step_days.max}` },
  { key: "min_train_rows", label: "Minimum training rows", hint: `${OVERRIDE_BOUNDS.min_train_rows.min} to ${OVERRIDE_BOUNDS.min_train_rows.max}` },
  { key: "horizons", label: "Horizons to evaluate (hours, comma separated)", hint: "For example 1, 24" },
];

export function TrainingRequestDialog({ open, onClose, onQueued }: { open: boolean; onClose: () => void; onQueued?: (run: TrainingRun) => void }) {
  const api = useApi();
  const [form, setForm] = useState<TrainingForm>(EMPTY_TRAINING_FORM);
  const [errors, setErrors] = useState<TrainingFormErrors>({});

  // Only APPROVED target definitions can be trained on; the server enforces this again (409).
  const targets = useQuery({
    queryKey: ["targets", "approved"],
    queryFn: () => api.forecasting.targets.list({ status: "APPROVED", limit: 200 }),
    enabled: open,
  });
  // GF-11: only FEEDER models are trained (a PBS forecast is the sum of its feeders' forecasts). Feeder models are for all-PBS
  // accounts only (a feeder can move between PBS); the server refuses anyone else.
  const allPbs = useCurrentUser()?.scope === "ALL";
  const feeders = useFeeders(open && allPbs);

  const queue = useApiMutation({
    mutationFn: (body: Record<string, unknown>) => api.forecasting.trainingRuns.request(body),
    invalidate: [["training-runs"], ["pipeline-status"]],
    successMessage: (run) => `Training run #${run.id} was queued. A background worker will pick it up; this page refreshes while it runs.`,
    onSuccess: (run) => { onQueued?.(run); onClose(); },
  });
  const { reset: resetMutation, clearError } = queue;
  useEffect(() => {
    if (open) { setForm(EMPTY_TRAINING_FORM); setErrors({}); resetMutation(); clearError(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when the dialog opens
  }, [open]);

  const set = <K extends keyof TrainingForm>(key: K, value: TrainingForm[K]) => setForm((p) => ({ ...p, [key]: value }));
  const setAdv = (key: keyof AdvancedForm, value: string) => setForm((p) => ({ ...p, advanced: { ...p.advanced, [key]: value } }));

  const submit = () => {
    const parsed = parseTrainingForm({ ...form, subject: "FEEDER" });
    if (!parsed.ok) { setErrors(parsed.errors); return; }
    setErrors({});
    queue.mutate(parsed.value as unknown as Record<string, unknown>);
  };

  const conflict = isErrorLike(queue.error) && queue.error.status === 409 ? describeTrainingConflict(queue.error.message) : null;
  const noTargets = targets.isSuccess && targets.data.items.length === 0;
  const common = (id: keyof TrainingFormErrors) => ({ "aria-invalid": errors[id] ? (true as const) : undefined, "aria-describedby": errors[id] ? `train-${id}-error` : undefined });

  return (
    <FormDialog
      open={open}
      title="Request a training run"
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Queue training"
      pending={queue.isPending}
      error={conflict ? null : queue.formError}
      requestId={queue.requestId}
    >
      <p className="mb-3 text-sm text-slate-700">
        Training runs in a background worker, never inside this request. A successful run creates a <strong>candidate</strong> model
        only; it must still be promoted on the Models screen before it produces forecasts. Models are trained per <strong>feeder</strong>:
        PBS, Zone, Grid and BREB forecasts add up feeder forecasts.
      </p>
      {!allPbs && <div className="mb-3"><Alert kind="info">Feeder models can be trained only by accounts that can see every PBS.</Alert></div>}
      {conflict && <div className="mb-3"><Alert kind="error">{conflict.text}</Alert></div>}
      {targets.isError && <div className="mb-3"><Alert kind="error">The list of approved target definitions could not be loaded.</Alert></div>}
      {noTargets && <div className="mb-3"><Alert kind="warning" title="No approved target definition">Training is blocked until the business approves a target definition.</Alert></div>}

      <Field id="train-target_definition_id" label="Target definition (approved only)" error={errors.target_definition_id}>
        <Select id="train-target_definition_id" value={form.target_definition_id} onChange={(e) => set("target_definition_id", e.target.value)} {...common("target_definition_id")}>
          <option value="">Choose…</option>
          {(targets.data?.items ?? []).map((t) => <option key={t.id} value={t.id}>{t.name} v{t.version}</option>)}
        </Select>
      </Field>
      <Field id="train-feeder_id" label="Feeder" error={errors.feeder_id}>
        <Select id="train-feeder_id" value={form.feeder_id ?? ""} onChange={(e) => set("feeder_id", e.target.value)} disabled={!allPbs} {...common("feeder_id")}>
          <option value="">Choose…</option>
          {(feeders.data ?? []).map((f) => <option key={f.id} value={f.id}>{f.code} {f.name}</option>)}
        </Select>
      </Field>
      <Field id="train-model_name" label="Model" error={errors.model_name}>
        <Select id="train-model_name" value={form.model_name} onChange={(e) => set("model_name", e.target.value)} {...common("model_name")}>
          {MODEL_NAMES.map((m) => <option key={m} value={m}>{m}</option>)}
        </Select>
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field id="train-date_from" label="History from (optional)" error={errors.date_from} hint="Leave blank for the server default window.">
          <Input id="train-date_from" type="date" value={form.date_from} onChange={(e) => set("date_from", e.target.value)} {...common("date_from")} />
        </Field>
        <Field id="train-date_to" label="History to (optional)" error={errors.date_to} hint="Defaults to yesterday.">
          <Input id="train-date_to" type="date" value={form.date_to} onChange={(e) => set("date_to", e.target.value)} {...common("date_to")} />
        </Field>
      </div>
      <details className="mb-2 rounded border border-slate-300 p-2">
        <summary className="cursor-pointer text-sm font-medium">Advanced evaluation settings (optional)</summary>
        <p className="my-2 text-xs text-slate-600">Blank fields use the server defaults. Short histories may not support many folds.</p>
        {ADVANCED.map((a) => (
          <Field key={a.key} id={`train-${a.key}`} label={a.label} hint={a.hint} error={errors[a.key]}>
            <Input id={`train-${a.key}`} inputMode={a.key === "horizons" ? "text" : "numeric"} value={form.advanced[a.key]} onChange={(e) => setAdv(a.key, e.target.value)} {...common(a.key)} />
          </Field>
        ))}
      </details>
    </FormDialog>
  );
}
