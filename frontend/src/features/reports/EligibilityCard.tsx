import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { EligibilityVersion } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input, Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { buildEligibilityBody, ELIGIBLE_CHOICES, eligibilityFormProblems, eligibilityFormValid } from "../../lib/eligibility";
import { formatDateTime } from "../../lib/format";
import { graceStateLabel as stateLabel } from "../../lib/grace";

const KEYS = [["eligibility-policy"], ["meta"], ["report"]];

/**
 * D-02: the central entry-eligibility policy. Which workflow statuses count as evidence in reports (when none are ticked) and in
 * new forecasting targets (when the target names none). DRAFT never counts. A change is versioned and takes effect at a future
 * time; reports and training runs record the version they used. Rendered only for a Super Admin (the server requires the
 * permission AND the role for reading too).
 */
export function EligibilityCard() {
  const api = useApi();
  const overview = useQuery({ queryKey: ["eligibility-policy"], queryFn: () => api.eligibility.get() });
  const [adding, setAdding] = useState(false);
  const [cancelling, setCancelling] = useState<EligibilityVersion | null>(null);
  const cancel = useApiMutation<EligibilityVersion, void>({
    mutationFn: (v) => api.eligibility.cancel(v.id), invalidate: KEYS, successMessage: "The scheduled change was cancelled.",
    onSuccess: () => setCancelling(null),
  });

  const columns = [
    col<EligibilityVersion>("Version", (v) => `v${v.version_no}`),
    col<EligibilityVersion>("Statuses counted", (v) => v.statuses.join(", ")),
    col<EligibilityVersion>("Takes effect", (v) => formatDateTime(v.effective_from)),
    col<EligibilityVersion>("State", (v) => stateLabel(v.state)),
    col<EligibilityVersion>("Reason", (v) => v.reason),
    col<EligibilityVersion>("Actions", (v) => (
      v.cancellable ? <Button variant="ghost" onClick={() => { cancel.clearError(); setCancelling(v); }}>Cancel change</Button> : null
    )),
  ];

  return (
    <section aria-labelledby="eligibility-h" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="eligibility-h" className="font-medium">Entry eligibility policy (global)</h2>
        <Button variant="secondary" onClick={() => setAdding(true)}>Schedule a change</Button>
      </div>
      <QueryState query={overview}>
        {(o) => (
          <>
            <p className="text-sm text-slate-700">
              Entries counted as evidence when a report has no statuses ticked and when a new forecasting target names none. Now in
              force: <strong>{o.current.statuses.join(", ")}</strong> (v{o.current.version_no}). Draft entries never count; entries
              returned for correction are drafts again. A change takes effect in the future; reports and training runs record the
              version they used, and existing targets keep their own statuses.
            </p>
            <DataTable data={o.versions} columns={columns} caption="Eligibility policy versions" />
            {adding && <AddDialog serverNow={o.server_time} current={o.current.statuses} onClose={() => setAdding(false)} />}
          </>
        )}
      </QueryState>
      <ConfirmDialog
        open={cancelling !== null} title="Cancel the scheduled change?" confirmLabel="Cancel change" danger
        message={cancelling ? `Version ${cancelling.version_no} (${cancelling.statuses.join(", ")} from ${formatDateTime(cancelling.effective_from)}) will be removed; the policy stays as it is.` : ""}
        pending={cancel.isPending} error={cancel.formError}
        onConfirm={() => { if (cancelling) cancel.mutate(cancelling); }} onCancel={() => setCancelling(null)}
      />
    </section>
  );
}

function AddDialog({ serverNow, current, onClose }: { serverNow: string; current: readonly string[]; onClose: () => void }) {
  const api = useApi();
  const [statuses, setStatuses] = useState<string[]>([...current]);
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const input = { statuses, effectiveFrom, reason };
  const problems = eligibilityFormProblems(input, current, serverNow);
  const save = useApiMutation<void, unknown>({
    mutationFn: () => api.eligibility.create(buildEligibilityBody(input, current, serverNow)),
    invalidate: KEYS, successMessage: "The policy change was scheduled.", onSuccess: onClose,
  });
  const show = (p: string | null) => (touched ? p ?? undefined : undefined);
  const toggle = (s: string) => setStatuses((v) => (v.includes(s) ? v.filter((x) => x !== s) : [...v, s]));
  return (
    <FormDialog
      open title="Schedule an eligibility policy change" onClose={onClose} submitLabel="Schedule" pending={save.isPending} error={save.formError}
      requestId={save.requestId}
      onSubmit={() => { setTouched(true); if (eligibilityFormValid(problems)) save.mutate(); }}
    >
      <fieldset aria-invalid={touched && problems.statuses !== null}>
        <legend className="mb-1 text-sm font-medium">Statuses that count</legend>
        <div className="flex flex-wrap gap-3">
          {ELIGIBLE_CHOICES.map((s) => (
            <label key={s} className="flex items-center gap-1 text-sm">
              <input type="checkbox" className="h-4 w-4" checked={statuses.includes(s)} onChange={() => toggle(s)} />
              {s}
            </label>
          ))}
        </div>
        <p className="mt-1 text-xs text-slate-600">DRAFT can never count. SUBMITTED entries are still awaiting review.</p>
        {show(problems.statuses) && <p role="alert" className="mt-1 text-xs text-red-700">{problems.statuses}</p>}
      </fieldset>
      <Field id="eligibility-effective" label="Takes effect (Asia/Dhaka)" error={show(problems.effectiveFrom)} hint="Must be in the future and after any change already scheduled.">
        <Input id="eligibility-effective" type="datetime-local" value={effectiveFrom} onChange={(e) => setEffectiveFrom(e.target.value)} aria-invalid={touched && problems.effectiveFrom !== null} />
      </Field>
      <Field id="eligibility-reason" label="Reason" error={show(problems.reason)} hint="Recorded in the audit trail.">
        <Textarea id="eligibility-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={touched && problems.reason !== null} />
      </Field>
    </FormDialog>
  );
}
