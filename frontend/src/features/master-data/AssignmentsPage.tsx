import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { Assignment } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input, Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { labelMap, useAllPbs, useFeeders, useGrids } from "../../hooks/useLookups";
import { usePaging } from "../../hooks/usePaging";
import { previewReassignment } from "../../lib/assignments";
import { isValidDay } from "../../lib/dates";
import { formatDate } from "../../lib/format";
import { can, PERM } from "../../lib/permissions";
import { SelectField, TextAreaField, TextField } from "./fields";

const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "Use a valid date").refine(isValidDay, "Use a valid date");
const optionalDay = z.union([z.literal(""), day]);
const order = (v: { effective_from: string; effective_to: string }, ctx: z.RefinementCtx) => {
  if (v.effective_to && v.effective_from && v.effective_to < v.effective_from) {
    ctx.addIssue({ code: "custom", path: ["effective_to"], message: "The end date must not be before the start date" });
  }
};
const createSchema = z.object({ feeder_id: z.string().min(1, "Choose a feeder"), pbs_id: z.string().min(1, "Choose a PBS"), effective_from: day, effective_to: optionalDay }).superRefine(order);
const editSchema = z.object({ effective_from: day, effective_to: optionalDay }).superRefine(order);
const reassignSchema = z.object({
  feeder_id: z.string().min(1, "Choose a feeder"), pbs_id: z.string().min(1, "Choose the new PBS"),
  effective_from: day, effective_to: optionalDay, reason: z.string().trim().min(3, "Give a reason (at least 3 characters)").max(500),
}).superRefine(order);
type CreateValues = z.infer<typeof createSchema>;
type EditValues = z.infer<typeof editSchema>;
type ReassignValues = z.infer<typeof reassignSchema>;

type Dialog = { kind: "create" } | { kind: "reassign" } | { kind: "edit"; item: Assignment } | null;
const KEYS = [["assignments"], ["lookup"]];

export function AssignmentsPage() {
  const api = useApi();
  const user = useCurrentUser();
  const canManage = can(user, PERM.MASTER_DATA_MANAGE);
  const { limit, offset, setOffset } = usePaging();
  const [pbsFilter, setPbsFilter] = useState("");
  const [feederFilter, setFeederFilter] = useState("");
  const [asOf, setAsOf] = useState("");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [deleting, setDeleting] = useState<Assignment | null>(null);

  const pbs = useAllPbs();
  const feeders = useFeeders();
  const grids = useGrids();
  const pbsLabels = labelMap(pbs.data, (p) => p.code);
  const gridCodes = labelMap(grids.data, (g) => g.code);
  const feederLabels = labelMap(feeders.data, (f) => `${gridCodes.get(f.grid_id) ?? "?"} / ${f.code}`);

  const query = useQuery({
    queryKey: ["assignments", limit, offset, pbsFilter, feederFilter, asOf],
    queryFn: () => api.assignments.list({ limit, offset, pbs_id: pbsFilter || null, feeder_id: feederFilter || null, as_of: asOf && isValidDay(asOf) ? asOf : null }),
    placeholderData: keepPreviousData,
  });

  const remove = useApiMutation<Assignment, void>({
    mutationFn: (a) => api.assignments.remove(a.id), invalidate: KEYS, successMessage: "The assignment was deleted.", onSuccess: () => setDeleting(null),
  });

  const columns = [
    col<Assignment>("Feeder", (a) => feederLabels.get(a.feeder_id) ?? `#${a.feeder_id}`),
    col<Assignment>("PBS", (a) => pbsLabels.get(a.pbs_id) ?? `#${a.pbs_id}`),
    col<Assignment>("Effective from", (a) => formatDate(a.effective_from)),
    col<Assignment>("Effective to (inclusive)", (a) => (a.effective_to ? formatDate(a.effective_to) : "Open-ended")),
    ...(canManage ? [col<Assignment>("Actions", (a) => (
      <div className="flex gap-1">
        <Button variant="ghost" onClick={() => setDialog({ kind: "edit", item: a })}>Correct dates</Button>
        <Button variant="ghost" onClick={() => { remove.clearError(); setDeleting(a); }}>Delete</Button>
      </div>
    ))] : []),
  ];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold">Feeder assignments</h1>
        {canManage && (
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => setDialog({ kind: "create" })}>Add assignment</Button>
            <Button onClick={() => setDialog({ kind: "reassign" })}>Reassign a feeder</Button>
          </div>
        )}
      </div>
      <p className="text-sm text-slate-600">Dates are inclusive. A feeder serves one PBS at a time; history is preserved when a feeder moves.</p>

      <div className="flex flex-wrap items-end gap-3">
        <Field id="f-pbs" label="PBS">
          <Select id="f-pbs" value={pbsFilter} onChange={(e) => { setPbsFilter(e.target.value); setOffset(0); }}>
            <option value="">All</option>
            {(pbs.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}
          </Select>
        </Field>
        <Field id="f-feeder" label="Feeder">
          <Select id="f-feeder" value={feederFilter} onChange={(e) => { setFeederFilter(e.target.value); setOffset(0); }}>
            <option value="">All</option>
            {(feeders.data ?? []).map((f) => <option key={f.id} value={f.id}>{feederLabels.get(f.id)}</option>)}
          </Select>
        </Field>
        <Field id="f-asof" label="Effective on" hint="Show only assignments in force on this date">
          <Input id="f-asof" type="date" value={asOf} onChange={(e) => { setAsOf(e.target.value); setOffset(0); }} />
        </Field>
      </div>

      <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage="No assignments match these filters.">
        {(p) => (
          <>
            <DataTable data={p.items} columns={columns} caption="Feeder to PBS assignments" />
            <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
          </>
        )}
      </QueryState>

      {dialog?.kind === "create" && <CreateDialog onClose={() => setDialog(null)} />}
      {dialog?.kind === "edit" && <EditDialog item={dialog.item} onClose={() => setDialog(null)} />}
      {dialog?.kind === "reassign" && <ReassignDialog onClose={() => setDialog(null)} />}

      <ConfirmDialog
        open={deleting !== null} title="Delete assignment" danger confirmLabel="Delete"
        message="An assignment that has measurements cannot be deleted; only mistaken, unused assignments can."
        pending={remove.isPending} error={remove.formError} onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </div>
  );
}

function useOptions() {
  const feeders = useFeeders();
  const grids = useGrids();
  const pbs = useAllPbs();
  const gridCodes = labelMap(grids.data, (g) => g.code);
  return {
    feederOptions: (feeders.data ?? []).map((f) => ({ value: String(f.id), label: `${gridCodes.get(f.grid_id) ?? "?"} / ${f.code} \u2013 ${f.name}` })),
    pbsOptions: (pbs.data ?? []).map((p) => ({ value: String(p.id), label: `${p.code} \u2013 ${p.name}` })),
  };
}

function CreateDialog({ onClose }: { onClose: () => void }) {
  const api = useApi();
  const { feederOptions, pbsOptions } = useOptions();
  const form = useForm<CreateValues>({ resolver: zodResolver(createSchema), defaultValues: { feeder_id: "", pbs_id: "", effective_from: "", effective_to: "" } });
  const save = useApiMutation<CreateValues, unknown>({
    mutationFn: (v) => api.assignments.create({ feeder_id: Number(v.feeder_id), pbs_id: Number(v.pbs_id), effective_from: v.effective_from, effective_to: v.effective_to || null }),
    invalidate: KEYS, successMessage: "The assignment was added.", onSuccess: onClose,
    onFieldErrors: (e) => { for (const [k, message] of Object.entries(e)) if (k in form.getValues()) form.setError(k as keyof CreateValues, { message }); },
  });
  return (
    <FormDialog open title="Add assignment" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <SelectField form={form} name="feeder_id" label="Feeder" options={feederOptions} />
      <SelectField form={form} name="pbs_id" label="PBS" options={pbsOptions} />
      <TextField form={form} name="effective_from" label="Effective from" type="date" />
      <TextField form={form} name="effective_to" label="Effective to (inclusive)" type="date" hint="Leave empty for open-ended." />
    </FormDialog>
  );
}

function EditDialog({ item, onClose }: { item: Assignment; onClose: () => void }) {
  const api = useApi();
  const form = useForm<EditValues>({ resolver: zodResolver(editSchema), defaultValues: { effective_from: item.effective_from, effective_to: item.effective_to ?? "" } });
  const save = useApiMutation<EditValues, unknown>({
    mutationFn: (v) => api.assignments.update(item.id, { effective_from: v.effective_from, effective_to: v.effective_to || null }),
    invalidate: KEYS, successMessage: "The dates were corrected.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="Correct assignment dates" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <p className="mb-3 text-sm text-slate-600">To move a feeder to a different PBS use “Reassign a feeder” instead: the PBS of an assignment never changes. Dates cannot be changed so that existing measurements fall outside them.</p>
      <TextField form={form} name="effective_from" label="Effective from" type="date" />
      <TextField form={form} name="effective_to" label="Effective to (inclusive)" type="date" hint="Leave empty for open-ended." />
    </FormDialog>
  );
}

function ReassignDialog({ onClose }: { onClose: () => void }) {
  const api = useApi();
  const { feederOptions, pbsOptions } = useOptions();
  const form = useForm<ReassignValues>({ resolver: zodResolver(reassignSchema), defaultValues: { feeder_id: "", pbs_id: "", effective_from: "", effective_to: "", reason: "" } });
  const [feederId, pbsId, from, to] = form.watch(["feeder_id", "pbs_id", "effective_from", "effective_to"]);
  const history = useQuery({
    queryKey: ["assignments", "feeder-history", feederId],
    queryFn: () => api.assignments.list({ feeder_id: Number(feederId), limit: 200 }),
    enabled: feederId !== "",
  });
  const ready = feederId !== "" && pbsId !== "" && isValidDay(from) && (to === "" || isValidDay(to));
  const preview = ready && history.data ? previewReassignment(history.data.items, Number(pbsId), from, to === "" ? null : to) : null;

  const save = useApiMutation<ReassignValues, unknown>({
    mutationFn: (v) => api.assignments.reassign({ feeder_id: Number(v.feeder_id), pbs_id: Number(v.pbs_id), effective_from: v.effective_from, effective_to: v.effective_to || null, reason: v.reason }),
    invalidate: KEYS, successMessage: "The feeder was reassigned.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="Reassign a feeder" onClose={onClose} submitLabel="Reassign"
      onSubmit={() => { if (preview && !preview.ok) return; void form.handleSubmit((v) => save.mutate(v))(); }}
      pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <SelectField form={form} name="feeder_id" label="Feeder" options={feederOptions} />
      <SelectField form={form} name="pbs_id" label="New PBS" options={pbsOptions} />
      <TextField form={form} name="effective_from" label="New assignment starts on" type="date" />
      <TextField form={form} name="effective_to" label="Ends on (inclusive, optional)" type="date" />
      <TextAreaField form={form} name="reason" label="Reason" rows={2} hint="Recorded in the audit trail." />
      <div aria-live="polite" className="mb-2">
        {preview?.ok && (
          <Alert kind="info" title="What will happen">
            <ul className="list-disc pl-5">
              {preview.truncate && <li>The current assignment ends on {formatDate(preview.truncate.newEnd)} (the day before).</li>}
              <li>The feeder serves the new PBS from {formatDate(preview.created.from)}{preview.created.to ? ` to ${formatDate(preview.created.to)}` : " onwards"}.</li>
              <li>Past measurements stay with the PBS that owned the feeder at the time.</li>
            </ul>
          </Alert>
        )}
        {preview && !preview.ok && <Alert kind="warning" title="This reassignment will not be accepted">{preview.error}</Alert>}
        {ready && !history.data && history.isPending && <p className="text-xs text-slate-600">Checking the feeder's history…</p>}
        {ready && history.isError && (
          <Alert kind="warning" title="No preview available">
            The feeder's current assignments could not be loaded, so what will happen cannot be shown here. The server still checks the reassignment when you save.
          </Alert>
        )}
        <p className="text-xs text-slate-600">The server makes the final check, including measurements that would be left outside an old assignment.</p>
      </div>
    </FormDialog>
  );
}
