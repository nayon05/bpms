import { useEffect, useState } from "react";
import type { Anomaly } from "../../api/types";
import { FormDialog } from "../../components/forms/FormDialog";
import { Field } from "../../components/forms/Field";
import { Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { isErrorLike } from "../../lib/apiErrors";
import {
  buildReview, describeAnomaly, NOTE_MAX, reviewErrorMessage, ruleLabel, type ReviewForm,
} from "../../lib/anomalies";
import { formatDateTime } from "../../lib/format";

const EMPTY: ReviewForm = { status: "", note: "" };

interface Props { anomaly: Anomaly | null; onClose: () => void; feederName: string; pbsName: string }

export function ReviewDialog({ anomaly, onClose, feederName, pbsName }: Props) {
  const api = useApi();
  const [form, setForm] = useState<ReviewForm>(EMPTY);
  const [errors, setErrors] = useState<{ status?: string; note?: string }>({});
  const id = anomaly?.id ?? null;

  const review = useApiMutation({
    mutationFn: (body: { status: "DISMISSED" | "CONFIRMED"; note: string }) => api.anomalies.review(id as number, body),
    invalidate: [["anomalies"]],
    successMessage: (a) => `Flag #${a.id} was ${a.status === "CONFIRMED" ? "confirmed" : "dismissed"}.`,
    onSuccess: () => onClose(),
  });
  const { reset: resetMutation, clearError } = review;
  useEffect(() => {
    if (id !== null) { setForm(EMPTY); setErrors({}); resetMutation(); clearError(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when a different flag is opened
  }, [id]);

  const submit = () => {
    const parsed = buildReview(form);
    if (!parsed.ok) { setErrors(parsed.errors); return; }
    setErrors({});
    review.mutate(parsed.body);
  };
  const friendly = isErrorLike(review.error) ? reviewErrorMessage(review.error) : null;

  return (
    <FormDialog
      open={anomaly !== null}
      title="Review flag"
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Save decision"
      pending={review.isPending}
      error={friendly ?? review.formError}
      requestId={review.requestId}
    >
      {anomaly && (
        <div className="mb-3 rounded border border-slate-200 bg-slate-50 p-2 text-sm">
          <p className="font-medium">{ruleLabel(anomaly.rule)}</p>
          <p>{describeAnomaly(anomaly)}</p>
          <p className="text-xs text-slate-600">
            {pbsName} / {feederName} / slot {formatDateTime(anomaly.ts_start)}
          </p>
        </div>
      )}
      <fieldset className="mb-3" aria-describedby={errors.status ? "review-status-error" : undefined}>
        <legend className="mb-1 text-sm font-medium text-slate-800">Decision</legend>
        <label className="mb-1 flex flex-wrap items-baseline gap-x-2 text-sm">
          <input type="radio" name="review-outcome" value="DISMISSED" checked={form.status === "DISMISSED"}
            onChange={() => setForm((p) => ({ ...p, status: "DISMISSED" }))} />
          <span className="font-medium">Dismiss</span>
          <span className="basis-full pl-6 text-xs text-slate-600">The value is fine (for example a real outage or a holiday).</span>
        </label>
        <label className="flex flex-wrap items-baseline gap-x-2 text-sm">
          <input type="radio" name="review-outcome" value="CONFIRMED" checked={form.status === "CONFIRMED"}
            onChange={() => setForm((p) => ({ ...p, status: "CONFIRMED" }))} />
          <span className="font-medium">Confirm</span>
          <span className="basis-full pl-6 text-xs text-slate-600">The value looks wrong and needs attention. This does not change the entry; correct it through the normal workflow.</span>
        </label>
        {errors.status && <p id="review-status-error" role="alert" className="mt-1 text-xs text-red-700">{errors.status}</p>}
      </fieldset>
      <Field id="review-note" label="Note" error={errors.note} hint={`Required. What did you check? Up to ${NOTE_MAX} characters.`}>
        <Textarea id="review-note" rows={3} value={form.note} aria-invalid={errors.note ? true : undefined}
          aria-describedby={errors.note ? "review-note-error" : undefined}
          onChange={(e) => setForm((p) => ({ ...p, note: e.target.value }))} />
      </Field>
      <p className="text-xs text-slate-600">A decision is final and is recorded in the audit log with your name.</p>
    </FormDialog>
  );
}
