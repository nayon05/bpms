import { useEffect, useState } from "react";
import type { TargetDefinition } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { Textarea } from "../../components/ui/Input";
import { HOUR_CONVENTIONS } from "../../contract/generated";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { isErrorLike } from "../../lib/apiErrors";
import { prettyEnum } from "../../lib/format";
import { describeSpec, MIXED_DEMAND_MESSAGE, specUsesMixedDemand } from "../../lib/targetSpec";
import { hourConventionExample, parseApproval } from "../../lib/targets";

export function ApproveTargetDialog({ target, onClose }: { target: TargetDefinition | null; onClose: () => void }) {
  const api = useApi();
  const [note, setNote] = useState("");
  const [convention, setConvention] = useState("");        // never preselected: the choice must be explicit
  const [errors, setErrors] = useState<Partial<Record<"approval_note" | "hour_convention", string>>>({});

  const approve = useApiMutation({
    mutationFn: (body: { approval_note: string; hour_convention: string }) => {
      if (!target) throw new Error("No definition selected");
      return api.forecasting.targets.approve(target.id, body);
    },
    invalidate: [["targets"], ["models"], ["pipeline-status"]],
    successMessage: (t) => `${t.name} v${t.version} is approved. Training on it is now possible.`,
    onSuccess: onClose,
  });
  const { reset: resetMutation, clearError } = approve;
  useEffect(() => {
    if (target) { setNote(""); setConvention(""); setErrors({}); resetMutation(); clearError(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when a different definition is opened
  }, [target?.id]);

  const submit = () => {
    const parsed = parseApproval(note, convention);
    if (!parsed.ok) { setErrors(parsed.errors); return; }
    setErrors({});
    approve.mutate(parsed.value);
  };

  // The server's own wording matters for policy refusals (for example "approver must be a different user").
  const policyMessage = isErrorLike(approve.error) && (approve.error.status === 403 || approve.error.status === 409) ? approve.error.message : null;

  return (
    <FormDialog
      open={target !== null}
      title={target ? `Approve ${target.name} v${target.version}` : "Approve definition"}
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Approve permanently"
      pending={approve.isPending}
      error={policyMessage ?? approve.formError}
      requestId={approve.requestId}
    >
      {target && (
        <dl className="mb-3 space-y-1 rounded border border-slate-300 bg-slate-50 p-2 text-sm">
          <div><dt className="inline font-medium">Source: </dt><dd className="inline">{prettyEnum(target.source_semantics)}</dd></div>
          <div><dt className="inline font-medium">Demand = </dt><dd className="inline">{describeSpec(target.spec)}</dd></div>
          <div><dt className="inline font-medium">Feeders combined by: </dt><dd className="inline">{prettyEnum(target.feeder_aggregation)}</dd></div>
          <div><dt className="inline font-medium">Entry statuses used: </dt><dd className="inline">{target.eligible_statuses.map(prettyEnum).join(", ")}</dd></div>
          <div><dt className="inline font-medium">Timezone: </dt><dd className="inline">{target.timezone}</dd></div>
        </dl>
      )}
      {target && specUsesMixedDemand(target.spec) && (
        <div className="mb-3">
          <Alert kind="error" title="This definition cannot be approved">{MIXED_DEMAND_MESSAGE}. Edit the draft first; the server refuses the approval.</Alert>
        </div>
      )}
      <div className="mb-3">
        <Alert kind="warning" title="Approval is permanent">
          An approved definition cannot be edited. Any later change needs a new version that is approved again. Approving it allows
          production training and presents figures based on it as official demand.
        </Alert>
      </div>
      <Field id="approve-note" label="Business sign-off reference" error={errors.approval_note} hint="Who approved this definition and where it is recorded (meeting, memo or ticket). At least 10 characters.">
        <Textarea id="approve-note" rows={3} value={note} onChange={(e) => setNote(e.target.value)} aria-invalid={errors.approval_note ? true : undefined} aria-describedby={errors.approval_note ? "approve-note-error" : "approve-note-hint"} />
      </Field>
      <fieldset className="mb-2" aria-describedby={errors.hour_convention ? "approve-convention-error" : undefined}>
        <legend className="mb-1 text-sm font-medium">What does an entry&apos;s hour number mean?</legend>
        <p className="mb-1 text-xs text-slate-600">Entry hours are hour-beginning for all data (decisions U-1 and U-2); confirm it explicitly.{target?.hour_convention && target.hour_convention !== "HOUR_BEGINNING" ? ` The draft records ${prettyEnum(target.hour_convention)}, which is no longer accepted.` : ""}</p>
        {HOUR_CONVENTIONS.map((c) => (
          <label key={c} className="mb-1 flex items-start gap-2 text-sm">
            <input type="radio" name="hour-convention" value={c} checked={convention === c} onChange={() => setConvention(c)} className="mt-1" />
            <span className="font-medium">{prettyEnum(c)}</span>
            <span className="block text-xs text-slate-600">{hourConventionExample(c)}</span>
          </label>
        ))}
        {errors.hour_convention && <p id="approve-convention-error" role="alert" className="mt-1 text-xs text-red-700">{errors.hour_convention}</p>}
      </fieldset>
    </FormDialog>
  );
}
