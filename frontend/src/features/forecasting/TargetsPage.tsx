import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { TargetDefinition } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Select } from "../../components/ui/Input";
import { TabPanel, Tabs } from "../../components/ui/Tabs";
import { TARGET_STATUSES } from "../../contract/generated";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { usePolicy } from "../../hooks/usePolicy";
import { targetApprovalNote } from "../../lib/policy";
import { useApiMutation } from "../../hooks/useApiMutation";
import { usePaging } from "../../hooks/usePaging";
import { formatDateTime, prettyEnum } from "../../lib/format";
import { can, PERM } from "../../lib/permissions";
import { describeSpec } from "../../lib/targetSpec";
import { RETIRE_REASON_MIN, targetActions } from "../../lib/targets";
import { ApproveTargetDialog } from "./ApproveTargetDialog";
import { QualityExplorer } from "./QualityExplorer";
import { TargetFormDialog, type TargetFormMode } from "./TargetFormDialog";

const TABS = [{ id: "definitions", label: "Definitions" }, { id: "quality", label: "Data quality" }] as const;
const DASH = "\u2014";

export function TargetsPage() {
  const api = useApi();
  const approvalNote = targetApprovalNote(usePolicy());
  const user = useCurrentUser();
  const { limit, offset, setOffset, params, setParams } = usePaging();
  const tab = params.get("tab") === "quality" ? "quality" : "definitions";
  const status = params.get("status") ?? "";
  const setParam = (key: string, value: string) =>
    setParams((p) => { const next = new URLSearchParams(p); if (value) next.set(key, value); else next.delete(key); next.delete("offset"); return next; }, { replace: true });

  const query = useQuery({
    queryKey: ["targets", "list", { limit, offset, status }],
    queryFn: () => api.forecasting.targets.list({ limit, offset, ...(status ? { status } : {}) }),
    placeholderData: keepPreviousData,
  });

  const [form, setForm] = useState<TargetFormMode | null>(null);
  const [approving, setApproving] = useState<TargetDefinition | null>(null);
  const [retiring, setRetiring] = useState<TargetDefinition | null>(null);
  const [deleting, setDeleting] = useState<TargetDefinition | null>(null);

  const retire = useApiMutation<{ t: TargetDefinition; reason: string }, TargetDefinition>({
    mutationFn: ({ t, reason }) => api.forecasting.targets.retire(t.id, reason),
    invalidate: [["targets"], ["models"], ["pipeline-status"]],
    successMessage: "The definition was retired.",
    onSuccess: () => setRetiring(null),
  });
  const remove = useApiMutation<TargetDefinition, void>({
    mutationFn: (t) => api.forecasting.targets.remove(t.id),
    invalidate: [["targets"]],
    successMessage: "The draft was deleted.",
    onSuccess: () => setDeleting(null),
  });

  const columns = [
    col<TargetDefinition>("Definition", (t) => <>{t.name} v{t.version}</>),
    col<TargetDefinition>("Status", (t) => <Badge tone={statusTone(t.status)}>{t.status}</Badge>),
    col<TargetDefinition>("Source", (t) => prettyEnum(t.source_semantics)),
    col<TargetDefinition>("Demand =", (t) => describeSpec(t.spec)),
    col<TargetDefinition>("Feeders combined by", (t) => prettyEnum(t.feeder_aggregation)),
    col<TargetDefinition>("Hour convention", (t) => (t.hour_convention ? prettyEnum(t.hour_convention) : "Not decided")),
    col<TargetDefinition>("Approved", (t) => (t.approved_at ? formatDateTime(t.approved_at) : DASH)),
    col<TargetDefinition>("Actions", (t) => {
      const a = targetActions(t, user);
      const label = `${t.name} v${t.version}`;
      return (
        <div className="flex flex-wrap gap-1">
          {a.includes("EDIT") && <Button variant="ghost" onClick={() => setForm({ kind: "edit", target: t })} aria-label={`Edit ${label}`}>Edit</Button>}
          {a.includes("APPROVE") && <Button variant="ghost" onClick={() => setApproving(t)} aria-label={`Approve ${label}`}>Approve</Button>}
          {a.includes("NEW_VERSION") && <Button variant="ghost" onClick={() => setForm({ kind: "version", from: t })} aria-label={`New version of ${label}`}>New version</Button>}
          {a.includes("RETIRE") && <Button variant="ghost" onClick={() => { retire.clearError(); setRetiring(t); }} aria-label={`Retire ${label}`}>Retire</Button>}
          {a.includes("DELETE") && <Button variant="ghost" onClick={() => { remove.clearError(); setDeleting(t); }} aria-label={`Delete ${label}`}>Delete</Button>}
        </div>
      );
    }),
  ];

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Target definitions</h1>
        {tab === "definitions" && can(user, PERM.FORECAST_TARGET_MANAGE) && <Button onClick={() => setForm({ kind: "create" })}>New definition</Button>}
      </div>
      <p className="text-sm text-slate-600">
        A target definition states exactly what &quot;demand&quot; means for forecasting. No model can be trained until the business has approved one.
      </p>
      {approvalNote && <Alert kind="info">{approvalNote}</Alert>}
      <Tabs tabs={TABS} active={tab} label="Target definitions" onChange={(id) => setParams((p) => { const n = new URLSearchParams(p); if (id === "definitions") n.delete("tab"); else n.set("tab", id); return n; }, { replace: true })} />

      <TabPanel id="definitions" active={tab}>
        <div className="space-y-3">
          <Field id="targets-status" label="Status">
            <Select id="targets-status" value={status} onChange={(e) => setParam("status", e.target.value)}>
              <option value="">All statuses</option>
              {TARGET_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
            </Select>
          </Field>
          <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage="No target definitions yet. Create a draft, check its data quality, then have it approved.">
            {(p) => (
              <>
                <DataTable data={p.items} columns={columns} caption="Target definitions" />
                <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
              </>
            )}
          </QueryState>
        </div>
      </TabPanel>
      <TabPanel id="quality" active={tab}><QualityExplorer /></TabPanel>

      <TargetFormDialog mode={form} onClose={() => setForm(null)} />
      <ApproveTargetDialog target={approving} onClose={() => setApproving(null)} />
      <ConfirmDialog
        open={retiring !== null}
        title="Retire definition"
        message={retiring ? `Retire ${retiring.name} v${retiring.version}? New training, promotion and rollback on it will be blocked. Models that are already active and forecasts already stored are not changed by retiring.` : ""}
        confirmLabel="Retire"
        danger
        requireReason
        minReasonLength={RETIRE_REASON_MIN}
        pending={retire.isPending}
        error={retire.formError}
        onCancel={() => setRetiring(null)}
        onConfirm={(reason) => retiring && reason && retire.mutate({ t: retiring, reason })}
      />
      <ConfirmDialog
        open={deleting !== null}
        title="Delete draft"
        message={deleting ? `Delete the draft ${deleting.name} v${deleting.version}? Only drafts can be deleted.` : ""}
        confirmLabel="Delete"
        danger
        pending={remove.isPending}
        error={remove.formError}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </div>
  );
}
