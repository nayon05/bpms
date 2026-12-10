import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { ReportViewerGrant } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { Input, Select, Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { useAllPbs } from "../../hooks/useLookups";
import { todayInTz } from "../../lib/dates";
import { formatDateTime } from "../../lib/format";
import { buildGrantBody, grantFormProblems, grantFormValid, grantReasonProblem, grantStateLabel, revokedByLabel } from "../../lib/reportAccess";

const KEYS = [["report-access"]];

/**
 * D-04 as amended by R1 (0039): PBS grants for REB report viewers. A REB_REPORT_VIEWER (BREB, no PBS of its own) reads only what a
 * Super Admin grants it, PBS by PBS, read-only, optionally until an end date. Revoking applies on the viewer's next request. Changing
 * the viewer's role, organization or active flag revokes every grant automatically. Rendered only for a Super Admin (the server requires the permission AND the role).
 */
export function ReportAccessCard() {
  const api = useApi();
  const [showEnded, setShowEnded] = useState(false);
  const [adding, setAdding] = useState(false);
  const [revoking, setRevoking] = useState<ReportViewerGrant | null>(null);
  const grants = useQuery({
    queryKey: ["report-access", showEnded],
    queryFn: () => api.reportAccess.list({ include_ended: showEnded, limit: 200 }),
  });
  const columns = [
    col<ReportViewerGrant>("Viewer", (g) => g.user_email),
    col<ReportViewerGrant>("Extra PBS", (g) => `${g.pbs_code} ${g.pbs_name}`),
    col<ReportViewerGrant>("Until", (g) => g.valid_to ?? "Until revoked"),
    col<ReportViewerGrant>("State", (g) => grantStateLabel(g.state)),
    col<ReportViewerGrant>("Reason", (g) => g.reason),
    col<ReportViewerGrant>("Granted", (g) => formatDateTime(g.granted_at)),
    col<ReportViewerGrant>("Revoked", (g) => (g.revoked_at
      ? `${formatDateTime(g.revoked_at)} (${revokedByLabel(g.revoked_at, g.revoked_by, (id) => `user #${id}`)}: ${g.revoke_reason ?? ""})`
      : "")),
    col<ReportViewerGrant>("Actions", (g) => (g.revoked_at === null
      ? <Button variant="ghost" onClick={() => setRevoking(g)}>Revoke</Button> : null)),
  ];
  return (
    <section aria-labelledby="report-access-h" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="report-access-h" className="font-medium">Report viewer access to other PBS</h2>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1 text-sm">
            <input type="checkbox" className="h-4 w-4" checked={showEnded} onChange={(e) => setShowEnded(e.target.checked)} />
            Show ended and revoked
          </label>
          <Button variant="secondary" onClick={() => setAdding(true)}>Grant a PBS</Button>
        </div>
      </div>
      <p className="text-sm text-slate-700">
        A REB report viewer has no PBS of its own: it reads only the PBS granted here. Each grant is read-only, individual, recorded
        with a reason and revocable at once. Changing the viewer's role, organization or active flag revokes all of them automatically.
      </p>
      <QueryState query={grants} isEmpty={(p) => p.items.length === 0} emptyMessage="No REB report viewer has been granted a PBS.">
        {(p) => <DataTable data={p.items} columns={columns} caption="Report viewer grants" />}
      </QueryState>
      {adding && <GrantDialog onClose={() => setAdding(false)} />}
      {revoking && <RevokeDialog grant={revoking} onClose={() => setRevoking(null)} />}
    </section>
  );
}

function GrantDialog({ onClose }: { onClose: () => void }) {
  const api = useApi();
  const viewers = useQuery({
    queryKey: ["users", "report-viewers"],
    queryFn: () => api.users.list({ role: "REB_REPORT_VIEWER", is_active: true, limit: 200 }),
  });
  const pbs = useAllPbs();
  const [userId, setUserId] = useState<number | null>(null);
  const [pbsId, setPbsId] = useState<number | null>(null);
  const [validTo, setValidTo] = useState("");
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const today = todayInTz();
  const home = viewers.data?.items.find((u) => u.id === userId)?.pbs_id ?? null;
  const input = { userId, pbsId, validTo, reason };
  const problems = grantFormProblems(input, home, today);
  const save = useApiMutation<void, unknown>({
    mutationFn: () => api.reportAccess.grant(buildGrantBody(input, home, today)),
    invalidate: KEYS, successMessage: "The PBS was granted; it applies on the viewer's next request.", onSuccess: onClose,
  });
  const show = (p: string | null) => (touched ? p ?? undefined : undefined);
  return (
    <FormDialog open title="Grant a REB report viewer a PBS" onClose={onClose} submitLabel="Grant" pending={save.isPending}
      error={save.formError} requestId={save.requestId}
      onSubmit={() => { setTouched(true); if (grantFormValid(problems)) save.mutate(); }}>
      {viewers.isError && <Alert kind="error">The list of report viewers could not be loaded; close this dialog and try again.</Alert>}
      {viewers.data !== undefined && viewers.data.items.length === 0 && (
        <Alert kind="info">There is no active REB report viewer. Only a REB_REPORT_VIEWER account of BREB can be granted PBS.</Alert>
      )}
      <Field id="ra-user" label="Report viewer" error={show(problems.userId)}>
        <Select id="ra-user" value={userId ?? ""} onChange={(e) => setUserId(e.target.value === "" ? null : Number(e.target.value))}>
          <option value="">Choose…</option>
          {(viewers.data?.items ?? []).map((u) => <option key={u.id} value={u.id}>{u.email}</option>)}
        </Select>
      </Field>
      <Field id="ra-pbs" label="PBS (read-only)" error={show(problems.pbsId)}>
        <Select id="ra-pbs" value={pbsId ?? ""} onChange={(e) => setPbsId(e.target.value === "" ? null : Number(e.target.value))}>
          <option value="">Choose…</option>
          {(pbs.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code} {p.name}</option>)}
        </Select>
      </Field>
      <Field id="ra-until" label="Until (optional, Asia/Dhaka, inclusive)" error={show(problems.validTo)} hint="Leave empty to keep it until revoked.">
        <Input id="ra-until" type="date" value={validTo} onChange={(e) => setValidTo(e.target.value)} />
      </Field>
      <Field id="ra-reason" label="Reason" error={show(problems.reason)} hint="Recorded in the audit trail.">
        <Textarea id="ra-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>
    </FormDialog>
  );
}

function RevokeDialog({ grant, onClose }: { grant: ReportViewerGrant; onClose: () => void }) {
  const api = useApi();
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const problem = grantReasonProblem(reason);
  const revoke = useApiMutation<void, unknown>({
    mutationFn: () => api.reportAccess.revoke(grant.id, reason.trim()), invalidate: KEYS,
    successMessage: "Access revoked; it stops on the viewer's next request.", onSuccess: onClose,
  });
  return (
    <FormDialog open title={`Revoke ${grant.pbs_code} for ${grant.user_email}?`} onClose={onClose} submitLabel="Revoke"
      pending={revoke.isPending} error={revoke.formError} requestId={revoke.requestId}
      onSubmit={() => { setTouched(true); if (problem === null) revoke.mutate(); }}>
      <Field id="ra-revoke-reason" label="Reason" error={touched ? problem ?? undefined : undefined} hint="Recorded in the audit trail.">
        <Textarea id="ra-revoke-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>
    </FormDialog>
  );
}
