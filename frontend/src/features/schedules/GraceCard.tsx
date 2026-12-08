import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { GraceVersion } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input, Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { formatDateTime } from "../../lib/format";
import { buildGraceBody, GRACE_MAX, GRACE_MIN, graceFormProblems, graceFormValid, graceStateLabel } from "../../lib/grace";

const KEYS = [["schedules", "grace"]];

/**
 * The global grace period (U-10, U-5). One value for every PBS and schedule: there is no override anywhere. A change is versioned,
 * takes effect at a future time, and never moves the deadline of a period that has already ended. Only a Super Admin can change it.
 */
export function GraceCard({ canManage }: { canManage: boolean }) {
  const api = useApi();
  const grace = useQuery({ queryKey: ["schedules", "grace"], queryFn: () => api.schedules.grace.get() });
  const [adding, setAdding] = useState(false);
  const [cancelling, setCancelling] = useState<GraceVersion | null>(null);
  const cancel = useApiMutation<GraceVersion, void>({
    mutationFn: (v) => api.schedules.grace.cancel(v.id), invalidate: KEYS, successMessage: "The scheduled change was cancelled.", onSuccess: () => setCancelling(null),
  });

  const columns = [
    col<GraceVersion>("Version", (v) => `v${v.version_no}`),
    col<GraceVersion>("Grace (minutes)", (v) => String(v.grace_minutes)),
    col<GraceVersion>("Takes effect", (v) => formatDateTime(v.effective_from)),
    col<GraceVersion>("State", (v) => graceStateLabel(v.state)),
    col<GraceVersion>("Reason", (v) => v.reason),
    ...(canManage ? [col<GraceVersion>("Actions", (v) => (
      v.cancellable ? <Button variant="ghost" onClick={() => { cancel.clearError(); setCancelling(v); }}>Cancel change</Button> : null
    ))] : []),
  ];

  return (
    <section aria-labelledby="grace-h" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="grace-h" className="font-medium">Grace period (global)</h2>
        {canManage && <Button variant="secondary" onClick={() => setAdding(true)}>Schedule a change</Button>}
      </div>
      <QueryState query={grace}>
        {(g) => (
          <>
            <p className="text-sm text-slate-700">
              Entries are on time until the grace period after a period ends; later entries need a reason. Now in force: <strong>{g.current.grace_minutes} minutes</strong>.
              Allowed range {g.minimum} to {g.maximum} minutes (default {g.default}). It is the same for every PBS and schedule.
              A change takes effect in the future and never moves the deadline of a period that has already ended.
            </p>
            <DataTable data={g.versions} columns={columns} caption="Grace period versions" />
            {adding && <AddDialog serverNow={g.server_time} onClose={() => setAdding(false)} />}
          </>
        )}
      </QueryState>
      <ConfirmDialog
        open={cancelling !== null} title="Cancel the scheduled change?" confirmLabel="Cancel change" danger
        message={cancelling ? `Version ${cancelling.version_no} (${cancelling.grace_minutes} minutes from ${formatDateTime(cancelling.effective_from)}) will be removed; the grace period stays as it is.` : ""}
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
  const problems = graceFormProblems(input, serverNow);
  const save = useApiMutation<void, unknown>({
    mutationFn: () => api.schedules.grace.create(buildGraceBody(input, serverNow)),
    invalidate: KEYS, successMessage: "The grace change was scheduled.", onSuccess: onClose,
  });
  const show = (p: string | null) => (touched ? p ?? undefined : undefined);
  return (
    <FormDialog
      open title="Schedule a grace period change" onClose={onClose} submitLabel="Schedule" pending={save.isPending} error={save.formError} requestId={save.requestId}
      onSubmit={() => { setTouched(true); if (graceFormValid(problems)) save.mutate(); }}
    >
      <Field id="grace-minutes" label="Grace period (minutes)" error={show(problems.minutes)} hint={`A whole number from ${GRACE_MIN} to ${GRACE_MAX}.`}>
        <Input id="grace-minutes" inputMode="numeric" value={minutes} onChange={(e) => setMinutes(e.target.value)} aria-invalid={touched && problems.minutes !== null} />
      </Field>
      <Field id="grace-effective" label="Takes effect (Asia/Dhaka)" error={show(problems.effectiveFrom)} hint="Must be in the future and after any change already scheduled.">
        <Input id="grace-effective" type="datetime-local" value={effectiveFrom} onChange={(e) => setEffectiveFrom(e.target.value)} aria-invalid={touched && problems.effectiveFrom !== null} />
      </Field>
      <Field id="grace-reason" label="Reason" error={show(problems.reason)} hint="Recorded in the audit trail.">
        <Textarea id="grace-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={touched && problems.reason !== null} />
      </Field>
    </FormDialog>
  );
}
