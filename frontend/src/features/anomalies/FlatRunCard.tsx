import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { FlatRunVersion } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input, Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import {
  buildFlatRunBody, FLAT_RUN_MAX, FLAT_RUN_MIN, flatRunFormProblems, flatRunFormValid, formatThreshold,
} from "../../lib/flatRun";
import { formatDateTime } from "../../lib/format";
import { graceStateLabel as stateLabel } from "../../lib/grace";

const KEYS = [["anomalies", "flat-run"]];

/**
 * U-8: the global flat-run threshold. A value unchanged for at least this much elapsed time is flagged for review (a missing period
 * ends the run). One value for every PBS, feeder and measure. A change is versioned and takes effect at a future time; existing
 * flags are never changed. Rendered only for a Super Admin (the server requires the permission AND the role for reading too).
 */
export function FlatRunCard() {
  const api = useApi();
  const overview = useQuery({ queryKey: ["anomalies", "flat-run"], queryFn: () => api.anomalies.flatRun.get() });
  const [adding, setAdding] = useState(false);
  const [cancelling, setCancelling] = useState<FlatRunVersion | null>(null);
  const cancel = useApiMutation<FlatRunVersion, void>({
    mutationFn: (v) => api.anomalies.flatRun.cancel(v.id), invalidate: KEYS, successMessage: "The scheduled change was cancelled.",
    onSuccess: () => setCancelling(null),
  });

  const columns = [
    col<FlatRunVersion>("Version", (v) => `v${v.version_no}`),
    col<FlatRunVersion>("Threshold", (v) => `${formatThreshold(v.threshold_minutes)} (${v.threshold_minutes} min)`),
    col<FlatRunVersion>("Takes effect", (v) => formatDateTime(v.effective_from)),
    col<FlatRunVersion>("State", (v) => stateLabel(v.state)),
    col<FlatRunVersion>("Reason", (v) => v.reason),
    col<FlatRunVersion>("Actions", (v) => (
      v.cancellable ? <Button variant="ghost" onClick={() => { cancel.clearError(); setCancelling(v); }}>Cancel change</Button> : null
    )),
  ];

  return (
    <section aria-labelledby="flat-run-h" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="flat-run-h" className="font-medium">Flat-run threshold (global)</h2>
        <Button variant="secondary" onClick={() => setAdding(true)}>Schedule a change</Button>
      </div>
      <QueryState query={overview}>
        {(o) => (
          <>
            <p className="text-sm text-slate-700">
              A value that stays exactly the same for at least this long is flagged for review as a possible stuck reading. Now in force:{" "}
              <strong>{formatThreshold(o.current.threshold_minutes)}</strong>. Allowed range {formatThreshold(o.minimum)} to {formatThreshold(o.maximum)}
              {" "}(default {formatThreshold(o.default)}). A missing period ends a run. It is the same for every PBS, feeder and measure.
              A change takes effect in the future; flags already raised are never changed.
            </p>
            <DataTable data={o.versions} columns={columns} caption="Flat-run threshold versions" />
            {adding && <AddDialog serverNow={o.server_time} onClose={() => setAdding(false)} />}
          </>
        )}
      </QueryState>
      <ConfirmDialog
        open={cancelling !== null} title="Cancel the scheduled change?" confirmLabel="Cancel change" danger
        message={cancelling ? `Version ${cancelling.version_no} (${formatThreshold(cancelling.threshold_minutes)} from ${formatDateTime(cancelling.effective_from)}) will be removed; the threshold stays as it is.` : ""}
        pending={cancel.isPending} error={cancel.formError}
        onConfirm={() => { if (cancelling) cancel.mutate(cancelling); }} onCancel={() => setCancelling(null)}
      />
    </section>
  );
}

function AddDialog({ serverNow, onClose }: { serverNow: string; onClose: () => void }) {
  const api = useApi();
  const [minutes, setMinutes] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const input = { minutes, effectiveFrom, reason };
  const problems = flatRunFormProblems(input, serverNow);
  const save = useApiMutation<void, unknown>({
    mutationFn: () => api.anomalies.flatRun.create(buildFlatRunBody(input, serverNow)),
    invalidate: KEYS, successMessage: "The threshold change was scheduled.", onSuccess: onClose,
  });
  const show = (p: string | null) => (touched ? p ?? undefined : undefined);
  return (
    <FormDialog
      open title="Schedule a flat-run threshold change" onClose={onClose} submitLabel="Schedule" pending={save.isPending} error={save.formError}
      requestId={save.requestId}
      onSubmit={() => { setTouched(true); if (flatRunFormValid(problems)) save.mutate(); }}
    >
      <Field id="flat-run-minutes" label="Threshold (minutes)" error={show(problems.minutes)}
        hint={`A whole number from ${FLAT_RUN_MIN} to ${FLAT_RUN_MAX} (1440 = 24 hours).`}>
        <Input id="flat-run-minutes" inputMode="numeric" value={minutes} onChange={(e) => setMinutes(e.target.value)} aria-invalid={touched && problems.minutes !== null} />
      </Field>
      <Field id="flat-run-effective" label="Takes effect (Asia/Dhaka)" error={show(problems.effectiveFrom)} hint="Must be in the future and after any change already scheduled.">
        <Input id="flat-run-effective" type="datetime-local" value={effectiveFrom} onChange={(e) => setEffectiveFrom(e.target.value)} aria-invalid={touched && problems.effectiveFrom !== null} />
      </Field>
      <Field id="flat-run-reason" label="Reason" error={show(problems.reason)} hint="Recorded in the audit trail.">
        <Textarea id="flat-run-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={touched && problems.reason !== null} />
      </Field>
    </FormDialog>
  );
}
