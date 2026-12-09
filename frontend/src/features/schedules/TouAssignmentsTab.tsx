import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { AssignMissingResult, TouAssignment, TouAssignmentHistory } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Select } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { labelMap, useAllPbs } from "../../hooks/useLookups";
import { isValidDay } from "../../lib/dates";
import { formatDate, formatDateTime } from "../../lib/format";
import { DEFAULT_LIMIT } from "../../lib/paging";
import { historyEventLabel, optionalReasonProblem, versionActions, MAX_REASON, MIN_REASON } from "../../lib/tou";
import { SelectField, TextAreaField, TextField } from "../master-data/fields";
import { TOU_KEYS, TOU_PREFIX } from "./touKeys";
import { useTouVersions, versionLabel, type VersionRow } from "./TouSchedulesTab";

const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "Use a valid date").refine(isValidDay, "Use a valid date");
const optionalReason = z.string().superRefine((v, ctx) => { const p = optionalReasonProblem(v); if (p) ctx.addIssue({ code: "custom", message: p }); });
const requiredReason = z.string().trim().min(MIN_REASON, `Give a reason (at least ${MIN_REASON} characters)`).max(MAX_REASON);
const createSchema = z.object({
  pbs_id: z.string().min(1, "Choose a PBS"), version_id: z.string().min(1, "Choose a TOU version"), effective_from: day,
  effective_to: z.union([z.literal(""), day]), reason: optionalReason,
}).superRefine((v, ctx) => {
  if (v.effective_to && v.effective_from && v.effective_to < v.effective_from) ctx.addIssue({ code: "custom", path: ["effective_to"], message: "The end date must not be before the start date" });
});
const changeSchema = z.object({ pbs_id: z.string().min(1, "Choose a PBS"), version_id: z.string().min(1, "Choose a TOU version"), effective_from: day, reason: requiredReason });
const missingSchema = z.object({ version_id: z.string().min(1, "Choose a TOU version"), effective_from: day, reason: optionalReason });
type CreateValues = z.infer<typeof createSchema>;
type ChangeValues = z.infer<typeof changeSchema>;
type MissingValues = z.infer<typeof missingSchema>;
type DialogKind = "create" | "change" | "missing" | null;

const DATE_RULE = "Must be after today. A PBS's first TOU assignment may start today.";
const optReason = (s: string) => (s.trim() === "" ? null : s.trim());

export function TouAssignmentsTab({ canManage }: { canManage: boolean }) {
  const api = useApi();
  const [pbsFilter, setPbsFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [histOffset, setHistOffset] = useState(0);
  const [dialog, setDialog] = useState<DialogKind>(null);
  const [cancelling, setCancelling] = useState<TouAssignment | null>(null);
  const [missingResult, setMissingResult] = useState<AssignMissingResult[] | null>(null);

  const pbs = useAllPbs();
  const pbsLabels = labelMap(pbs.data, (p) => p.code);
  const { rows: versions, query: versionsQuery } = useTouVersions();
  const labels = new Map(versions.map((v) => [v.id, versionLabel(v)]));
  const assignable = versions.filter((v) => versionActions(v.status, canManage).assignable);

  const assignments = useQuery({
    queryKey: [...TOU_PREFIX, "assignments", pbsFilter, offset],
    queryFn: () => api.schedules.tou.assignments.list({ pbs_id: pbsFilter || null, limit: DEFAULT_LIMIT, offset }),
    placeholderData: keepPreviousData,
  });
  const history = useQuery({
    queryKey: [...TOU_PREFIX, "assignment-history", pbsFilter, histOffset],
    queryFn: () => api.schedules.tou.assignments.history({ pbs_id: pbsFilter || null, limit: DEFAULT_LIMIT, offset: histOffset }),
    placeholderData: keepPreviousData,
  });
  const cancel = useApiMutation<{ id: number; reason: string }, void>({
    mutationFn: ({ id, reason }) => api.schedules.tou.assignments.remove(id, reason), invalidate: TOU_KEYS,
    successMessage: "The assignment was cancelled. The history keeps it.", onSuccess: () => setCancelling(null),
  });

  const pbsName = (id: number) => pbsLabels.get(id) ?? `#${id}`;
  const versionName = (id: number) => labels.get(id) ?? `version #${id}`;
  const columns = [
    col<TouAssignment>("PBS", (a) => pbsName(a.pbs_id)),
    col<TouAssignment>("TOU schedule", (a) => versionName(a.tou_schedule_version_id)),
    col<TouAssignment>("Effective from", (a) => formatDate(a.effective_from)),
    col<TouAssignment>("Effective to (inclusive)", (a) => (a.effective_to ? formatDate(a.effective_to) : "Open-ended")),
    ...(canManage ? [col<TouAssignment>("Actions", (a) => (
      <Button variant="ghost" aria-label={`Cancel the assignment of ${pbsName(a.pbs_id)} from ${a.effective_from}`} onClick={() => { cancel.clearError(); setCancelling(a); }}>Cancel</Button>
    ))] : []),
  ];
  const historyColumns = [
    col<TouAssignmentHistory>("When", (h) => formatDateTime(h.recorded_at)),
    col<TouAssignmentHistory>("Event", (h) => historyEventLabel(h.event)),
    col<TouAssignmentHistory>("PBS", (h) => pbsName(h.pbs_id)),
    col<TouAssignmentHistory>("TOU schedule", (h) => versionName(h.tou_schedule_version_id)),
    col<TouAssignmentHistory>("Period", (h) => `${formatDate(h.effective_from)} – ${h.effective_to ? formatDate(h.effective_to) : "open-ended"}`
      + (h.previous_effective_to !== null && h.previous_effective_to !== h.effective_to ? ` (was to ${formatDate(h.previous_effective_to)})` : "")),
    col<TouAssignmentHistory>("Reason", (h) => h.reason ?? ""),
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-3xl text-sm text-slate-600">
          Which TOU schedule applies to each PBS, by date (inclusive). Only active versions can be assigned, and nothing is assigned automatically.
          A started assignment is history: it is ended by a change, never edited, and only an assignment that has not started can be cancelled.
        </p>
        {canManage && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => { setMissingResult(null); setDialog("missing"); }}>Assign to PBS without a TOU schedule</Button>
            <Button variant="secondary" onClick={() => setDialog("create")}>Add assignment</Button>
            <Button onClick={() => setDialog("change")}>Change a PBS TOU schedule</Button>
          </div>
        )}
      </div>
      {versionsQuery.isError && (
        <Alert kind="error">The TOU schedule versions could not be loaded, so schedule names are shown by number and none can be chosen. Reload the page to try again.</Alert>
      )}
      {canManage && assignable.length === 0 && versions.length > 0 && (
        <Alert kind="info">No TOU version is active yet. Activate a version on the Schedules tab before assigning it.</Alert>
      )}
      <div className="w-64">
        <Field id="tou-pbs" label="PBS">
          <Select id="tou-pbs" value={pbsFilter} onChange={(e) => { setPbsFilter(e.target.value); setOffset(0); setHistOffset(0); }}>
            <option value="">All</option>
            {(pbs.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}
          </Select>
        </Field>
      </div>
      <QueryState query={assignments} isEmpty={(p) => p.total === 0} emptyMessage="No TOU assignments yet.">
        {(p) => (
          <>
            <DataTable data={p.items} columns={columns} caption="PBS TOU schedule assignments" />
            <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
          </>
        )}
      </QueryState>

      <section aria-labelledby="tou-hist" className="space-y-2">
        <h3 id="tou-hist" className="font-medium">Assignment history (newest first)</h3>
        <QueryState query={history} isEmpty={(p) => p.total === 0} emptyMessage="No changes recorded yet.">
          {(p) => (
            <>
              <DataTable data={p.items} columns={historyColumns} caption="PBS TOU assignment history" />
              <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setHistOffset} />
            </>
          )}
        </QueryState>
      </section>

      {dialog === "create" && <CreateDialog versions={assignable} onClose={() => setDialog(null)} />}
      {dialog === "change" && <ChangeDialog versions={assignable} onClose={() => setDialog(null)} />}
      {dialog === "missing" && (
        <MissingDialog versions={assignable} result={missingResult} pbsName={pbsName} onDone={setMissingResult}
          onClose={() => { setDialog(null); setMissingResult(null); }} />
      )}
      <ConfirmDialog
        open={cancelling !== null} title="Cancel assignment" danger confirmLabel="Cancel assignment" requireReason
        message="Only an assignment that has not started yet can be cancelled. It stays in the assignment history with your reason."
        pending={cancel.isPending} error={cancel.formError} onCancel={() => setCancelling(null)}
        onConfirm={(reason) => cancelling && reason && cancel.mutate({ id: cancelling.id, reason })}
      />
    </div>
  );
}

function useOptions(versions: readonly VersionRow[]) {
  const pbs = useAllPbs();
  return {
    pbsOptions: (pbs.data ?? []).map((p) => ({ value: String(p.id), label: `${p.code} – ${p.name}` })),
    versionOptions: versions.map((v) => ({ value: String(v.id), label: versionLabel(v) })),
  };
}

function CreateDialog({ versions, onClose }: { versions: readonly VersionRow[]; onClose: () => void }) {
  const api = useApi();
  const { pbsOptions, versionOptions } = useOptions(versions);
  const form = useForm<CreateValues>({ resolver: zodResolver(createSchema), defaultValues: { pbs_id: "", version_id: "", effective_from: "", effective_to: "", reason: "" } });
  const save = useApiMutation<CreateValues, TouAssignment>({
    mutationFn: (v) => api.schedules.tou.assignments.create({
      pbs_id: Number(v.pbs_id), tou_schedule_version_id: Number(v.version_id), effective_from: v.effective_from, effective_to: v.effective_to || null, reason: optReason(v.reason),
    }),
    invalidate: TOU_KEYS, successMessage: "The TOU assignment was added.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="Add TOU assignment" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <SelectField form={form} name="pbs_id" label="PBS" options={pbsOptions} />
      <SelectField form={form} name="version_id" label="TOU schedule version (active)" options={versionOptions} />
      <TextField form={form} name="effective_from" label="Effective from" type="date" hint={DATE_RULE} />
      <TextField form={form} name="effective_to" label="Effective to (inclusive)" type="date" hint="Leave empty for open-ended." />
      <TextAreaField form={form} name="reason" label="Reason (optional)" rows={2} hint="Kept in the assignment history." />
    </FormDialog>
  );
}

function ChangeDialog({ versions, onClose }: { versions: readonly VersionRow[]; onClose: () => void }) {
  const api = useApi();
  const { pbsOptions, versionOptions } = useOptions(versions);
  const form = useForm<ChangeValues>({ resolver: zodResolver(changeSchema), defaultValues: { pbs_id: "", version_id: "", effective_from: "", reason: "" } });
  const save = useApiMutation<ChangeValues, TouAssignment>({
    mutationFn: (v) => api.schedules.tou.assignments.change({
      pbs_id: Number(v.pbs_id), tou_schedule_version_id: Number(v.version_id), effective_from: v.effective_from, reason: v.reason.trim(),
    }),
    invalidate: TOU_KEYS, successMessage: "The TOU schedule was changed.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="Change a PBS TOU schedule" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <p className="mb-3 text-sm text-slate-600">The current assignment ends the day before the new one starts; the history keeps both.</p>
      <SelectField form={form} name="pbs_id" label="PBS" options={pbsOptions} />
      <SelectField form={form} name="version_id" label="New TOU schedule version (active)" options={versionOptions} />
      <TextField form={form} name="effective_from" label="Effective from" type="date" hint="Must be after today." />
      <TextAreaField form={form} name="reason" label="Reason" rows={2} />
    </FormDialog>
  );
}

function MissingDialog({ versions, result, pbsName, onDone, onClose }: {
  versions: readonly VersionRow[]; result: AssignMissingResult[] | null; pbsName: (id: number) => string; onDone: (r: AssignMissingResult[]) => void; onClose: () => void;
}) {
  const api = useApi();
  const { versionOptions } = useOptions(versions);
  const form = useForm<MissingValues>({ resolver: zodResolver(missingSchema), defaultValues: { version_id: "", effective_from: "", reason: "" } });
  const save = useApiMutation<MissingValues, AssignMissingResult[]>({
    mutationFn: (v) => api.schedules.tou.assignments.assignMissing({ tou_schedule_version_id: Number(v.version_id), effective_from: v.effective_from, reason: optReason(v.reason) }),
    invalidate: TOU_KEYS, onSuccess: onDone,
  });
  const created = (result ?? []).filter((r) => r.outcome === "CREATED").length;
  const skipped = (result ?? []).filter((r) => r.outcome !== "CREATED");
  return (
    <FormDialog open title="Assign a TOU schedule to every PBS without one" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <p className="mb-3 text-sm text-slate-600">PBS that already have a TOU schedule are not touched. Each PBS is judged on its own: one that cannot be assigned is listed afterwards with the reason.</p>
      <SelectField form={form} name="version_id" label="TOU schedule version (active)" options={versionOptions} />
      <TextField form={form} name="effective_from" label="Effective from" type="date" hint={DATE_RULE} />
      <TextAreaField form={form} name="reason" label="Reason (optional)" rows={2} />
      {result && (
        <Alert kind={skipped.length > 0 ? "warning" : "success"} title="Result">
          <p>{created} assigned, {skipped.length} skipped.</p>
          {skipped.length > 0 && <ul className="mt-1 list-disc pl-5">{skipped.map((r) => <li key={r.pbs_id}>{pbsName(r.pbs_id)}: {r.message ?? r.code ?? "skipped"}</li>)}</ul>}
        </Alert>
      )}
    </FormDialog>
  );
}
