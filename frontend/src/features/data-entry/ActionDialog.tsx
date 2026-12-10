import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { Entry } from "../../api/types";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { Input, Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { isErrorLike } from "../../lib/apiErrors";
import { buildTransition, currentValues, transitionErrorHint, type TransitionBody, type TransitionErrors } from "../../lib/entryReview";
import { entryPeriodLabel } from "../../lib/operationalTime";
import { DEMAND_DERIVED_NOTE, demandSourceLabel, WRITABLE_FIELDS, type WritableField } from "../../lib/entryValidation";
import { formatMw } from "../../lib/format";
import { ACTION_LABELS, type ActionHint } from "../../lib/workflow";

const FIELD_LABELS: Record<WritableField, string> = {
  received_from_grid_mw: "Received from grid (MW)", local_generation_mw: "Local generation (MW)",
  loadshed_mw: "Load-shedding (MW)", loss_mw: "System loss (MW)",
};

/** One workflow action on one entry. Collects a reason and/or new values only when the backend requires them. */
export function ActionDialog({ entry, hint, feederLabel, onClose }: { entry: Entry; hint: ActionHint; feederLabel: string; onClose: () => void }) {
  const api = useApi();
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [values, setValues] = useState(currentValues(entry));
  const [errors, setErrors] = useState<TransitionErrors>({});
  const label = ACTION_LABELS[hint.action];

  const run = useApiMutation<TransitionBody, Entry>({
    mutationFn: (body) => api.entries.transition(entry.id, body),
    invalidate: [["entries"], ["entry-grid"]],
    successMessage: `${label}: done.`,
    onSuccess: onClose,
  });

  // A stale version means the row changed underneath us: refresh the list so the next attempt uses current data.
  const failure = run.error;
  useEffect(() => {
    if (isErrorLike(failure) && failure.status === 409) void queryClient.invalidateQueries({ queryKey: ["entries"] });
  }, [failure, queryClient]);

  function submit() {
    const built = buildTransition(hint, entry, { reason, values });
    if (!built.ok) { setErrors(built.errors); return; }
    setErrors({});
    run.mutate(built.body);
  }

  return (
    <FormDialog
      open title={`${label} entry`} submitLabel={label} onClose={onClose} onSubmit={submit} pending={run.isPending}
      error={isErrorLike(failure) ? transitionErrorHint(failure) : run.formError} requestId={run.requestId}
    >
      <p className="mb-3 text-sm">
        {feederLabel}, {entry.entry_date}, {entryPeriodLabel(entry)}. Current status: <strong>{entry.status}</strong>. New status: <strong>{hint.to}</strong>.
      </p>
      {hint.editsValues && (
        <fieldset className="mb-2">
          <legend className="mb-1 text-sm font-medium">New values (change at least one)</legend>
          {errors.values && <p role="alert" className="mb-1 text-xs text-red-700">{errors.values}</p>}
          <div className="grid grid-cols-2 gap-2">
            {WRITABLE_FIELDS.map((f) => (
              <Field key={f} id={`v-${f}`} label={FIELD_LABELS[f]} error={errors[f]}>
                <Input id={`v-${f}`} inputMode="decimal" value={values[f]} aria-invalid={!!errors[f]} onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))} />
              </Field>
            ))}
          </div>
          <p className="mt-2 text-xs text-slate-600">
            Current demand: {formatMw(entry.demand_mw, 3)}{demandSourceLabel(entry.demand_source) ? ` (${demandSourceLabel(entry.demand_source)})` : ""}. {DEMAND_DERIVED_NOTE}
          </p>
        </fieldset>
      )}
      {hint.reasonRequired && (
        <Field id="reason" label="Reason" error={errors.reason} hint="Recorded with the revision and in the audit trail.">
          <Textarea id="reason" rows={3} value={reason} aria-invalid={!!errors.reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
      )}
      {!hint.reasonRequired && !hint.editsValues && <p className="text-sm text-slate-600">Confirm to apply this action.</p>}
    </FormDialog>
  );
}
