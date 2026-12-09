import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import type { DelegationOverview, DelegationVersion } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { ACTION_LABEL, changeProblem, diff, grantsFrom, key, keysOf } from "../../lib/adminDelegation";
import { formatDateTime, prettyEnum } from "../../lib/format";

const KEYS = [["admin-delegation"]];

/**
 * D-05: what PBS admins may do to operator and report-viewer accounts of their own PBS. Rendered only for a Super Admin (the
 * server requires the permission AND the role). Saving creates a new version with a reason; it applies on the next request.
 */
export function AdminDelegationCard() {
  const api = useApi();
  const overview = useQuery({ queryKey: ["admin-delegation", "overview"], queryFn: () => api.adminDelegation.overview() });
  return (
    <section aria-labelledby="admin-delegation-h" className="space-y-2">
      <h2 id="admin-delegation-h" className="font-medium">What PBS admins may do</h2>
      <p className="text-sm text-slate-700">
        PBS admins manage only accounts of their own PBS. PBS admin and super admin accounts are always managed by a super admin.
        Whatever is chosen here, nobody can move an account to another PBS (super admins excepted), act on their own role, status or
        password, or remove the last active super admin. A change applies immediately and is recorded with its reason.
      </p>
      <QueryState query={overview}>{(o) => <Editor overview={o} />}</QueryState>
    </section>
  );
}

function Editor({ overview }: { overview: DelegationOverview }) {
  const api = useApi();
  const grants = overview.current.grants;
  const current = useMemo(() => keysOf(grants), [grants]);
  const [checked, setChecked] = useState<Set<string>>(() => new Set(current));
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  useEffect(() => { setChecked(new Set(current)); }, [current]);          // a new version (ours or another admin's) resets the form
  const d = diff(current, checked);
  const problem = changeProblem(current, checked, reason);
  const save = useApiMutation<void, unknown>({
    mutationFn: () => api.adminDelegation.change({ grants: grantsFrom(checked, overview.roles, overview.actions), reason: reason.trim() }),
    invalidate: KEYS, successMessage: "Saved; it applies to PBS admins on their next request.",
    onSuccess: () => { setReason(""); setTouched(false); },
  });
  const toggle = (k: string) => setChecked((prev) => { const n = new Set(prev); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const columns = [
    col<DelegationVersion>("Version", (v) => `${v.version_no}${v.current ? " (in force)" : ""}`),
    col<DelegationVersion>("Since", (v) => formatDateTime(v.effective_from)),
    col<DelegationVersion>("Allowed", (v) => (v.grants.length === 0 ? "Nothing"
      : v.grants.map((g) => `${prettyEnum(g.role)}: ${ACTION_LABEL[g.action] ?? g.action}`).join("; "))),
    col<DelegationVersion>("Reason", (v) => v.reason),
    col<DelegationVersion>("By", (v) => (v.created_by === null ? "Baseline" : `user #${v.created_by}`)),
  ];
  return (
    <div className="space-y-3">
      <table className="text-sm" aria-label="Delegation matrix">
        <thead>
          <tr>
            <th scope="col" className="pr-4 text-left">Account role</th>
            {overview.actions.map((a) => <th key={a} scope="col" className="px-2 text-left font-normal">{ACTION_LABEL[a] ?? a}</th>)}
          </tr>
        </thead>
        <tbody>
          {overview.roles.map((r) => (
            <tr key={r}>
              <th scope="row" className="pr-4 text-left font-normal">{prettyEnum(r)}</th>
              {overview.actions.map((a) => (
                <td key={a} className="px-2">
                  <input type="checkbox" className="h-4 w-4" checked={checked.has(key(r, a))} onChange={() => toggle(key(r, a))}
                    aria-label={`${prettyEnum(r)}: ${ACTION_LABEL[a] ?? a}`} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {(d.added.length > 0 || d.removed.length > 0) && (
        <p className="text-sm" role="status">
          {d.added.length > 0 && <>Adds {d.added.length}. </>}{d.removed.length > 0 && <>Removes {d.removed.length}. </>}
          Version {overview.current.version_no} is in force until you save.
        </p>
      )}
      <Field id="ad-reason" label="Reason for the change" error={touched && problem !== "Nothing has changed." ? problem ?? undefined : undefined}
        hint="Recorded in the audit trail.">
        <Textarea id="ad-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>
      {save.formError && <p role="alert" className="text-sm text-red-700">{save.formError}</p>}
      <div className="flex gap-2">
        <Button disabled={save.isPending || (d.added.length === 0 && d.removed.length === 0)}
          onClick={() => { setTouched(true); if (problem === null) save.mutate(); }}>Save new version</Button>
        <Button variant="ghost" disabled={d.added.length === 0 && d.removed.length === 0} onClick={() => setChecked(new Set(current))}>Undo changes</Button>
      </div>
      <DataTable data={overview.versions} columns={columns} caption="Delegation history" />
    </div>
  );
}
