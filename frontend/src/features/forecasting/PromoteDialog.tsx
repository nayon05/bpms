import { useEffect, useState, type FormEvent } from "react";
import type { ModelOut } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { Input } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { isErrorLike } from "../../lib/apiErrors";
import { parseAcceptanceFailure } from "../../lib/models";
import { parseCriteria, type CriteriaForm } from "../../lib/promotion";

// Deliberately EMPTY: the business has not defined acceptance thresholds, so nothing is pre-filled.
const EMPTY: CriteriaForm = { min_relative_wape_improvement_pct: "", max_abs_bias_pct: "", min_folds: "", min_test_rows: "", required_horizons: "" };

const FIELDS: { key: keyof CriteriaForm; label: string; hint: string; inputMode: "decimal" | "numeric" | "text" }[] = [
  { key: "min_relative_wape_improvement_pct", label: "Minimum WAPE improvement over the strongest baseline (%)", hint: "Applied overall and at each required horizon.", inputMode: "decimal" },
  { key: "max_abs_bias_pct", label: "Maximum absolute bias (% of mean actual)", hint: "0 or more.", inputMode: "decimal" },
  { key: "min_folds", label: "Minimum evaluation folds", hint: "Whole number, at least 1.", inputMode: "numeric" },
  { key: "min_test_rows", label: "Minimum test rows", hint: "Whole number, at least 1.", inputMode: "numeric" },
  { key: "required_horizons", label: "Required horizons (hours, comma separated)", hint: "Each listed horizon must meet the improvement bar on its own.", inputMode: "text" },
];

export function PromoteDialog({ model, onClose }: { model: ModelOut | null; onClose: () => void }) {
  const api = useApi();
  const [form, setForm] = useState<CriteriaForm>(EMPTY);
  const [errors, setErrors] = useState<Partial<Record<keyof CriteriaForm, string>>>({});

  const promote = useApiMutation({
    mutationFn: (body: Parameters<typeof api.forecasting.models.promote>[1]) => {
      if (!model) throw new Error("No model selected");
      return api.forecasting.models.promote(model.id, body);
    },
    invalidate: [["models"], ["forecast"], ["overview"], ["pipeline-status"]],
    successMessage: "The model was promoted and is now the active model.",
    onSuccess: onClose,
  });
  const { reset: resetMutation } = promote;
  useEffect(() => {
    if (model) { setForm(EMPTY); setErrors({}); resetMutation(); promote.clearError(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when a different model is opened
  }, [model?.id]);

  const submit = (_e: FormEvent<HTMLFormElement>) => {
    const parsed = parseCriteria(form);
    if (!parsed.ok) { setErrors(parsed.errors); return; }
    setErrors({});
    promote.mutate(parsed.value);
  };

  const failure = isErrorLike(promote.error) && promote.error.status === 409 ? parseAcceptanceFailure(promote.error.message) : null;

  return (
    <FormDialog
      open={model !== null}
      title={model ? `Promote model #${model.id}` : "Promote model"}
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Promote"
      pending={promote.isPending}
      error={failure && failure.length > 0 ? null : promote.formError}
      requestId={promote.requestId}
    >
      <p className="mb-3 text-sm text-slate-700">
        Promotion makes this model the one used for forecasts and archives the current active model. The thresholds you enter are checked
        against the stored evaluation and recorded with the model. Enter them explicitly; there are no defaults.
      </p>
      {failure && failure.length > 0 && (
        <div className="mb-3">
          <Alert kind="error" title="The model does not meet these criteria">
            <ul className="list-disc pl-5 text-sm">
              {failure.map((f) => <li key={f.check}>{f.label}: observed {f.observed}, required {f.required}</li>)}
            </ul>
          </Alert>
        </div>
      )}
      {FIELDS.map((f) => (
        <Field key={f.key} id={`promote-${f.key}`} label={f.label} hint={f.hint} error={errors[f.key]}>
          <Input
            id={`promote-${f.key}`}
            inputMode={f.inputMode}
            value={form[f.key]}
            aria-invalid={errors[f.key] ? true : undefined}
            aria-describedby={errors[f.key] ? `promote-${f.key}-error` : `promote-${f.key}-hint`}
            onChange={(e) => setForm((prev) => ({ ...prev, [f.key]: e.target.value }))}
          />
        </Field>
      ))}
    </FormDialog>
  );
}
