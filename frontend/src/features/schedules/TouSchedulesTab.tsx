import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { TouSchedule, TouVersion } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Dialog } from "../../components/ui/Dialog";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { formatDateTime } from "../../lib/format";
import { describeProblem, versionActions, versionStatusLabel, type BandProblem } from "../../lib/tou";
import { SelectField, TextAreaField, TextField } from "../master-data/fields";
import { TouBandsDialog } from "./TouBandsDialog";
import { TOU_KEYS, TOU_PREFIX } from "./touKeys";

export interface VersionRow extends TouVersion { schedule_key: string }

export const versionLabel = (v: { schedule_key: string; version_no: number }) => `${v.schedule_key} v${v.version_no}`;

/** Every version of every TOU schedule (at most 200 schedules; there are only a few tariffs), with its schedule key. */
export function useTouVersions() {
  const api = useApi();
  // state-audit: q - returned as `query`; every caller renders it through QueryState or shows its isError
  const q = useQuery({ queryKey: [...TOU_PREFIX, "list"], queryFn: () => api.schedules.tou.list({ limit: 200 }) });
  const rows: VersionRow[] = (q.data?.items ?? []).flatMap((s) => s.versions.map((v) => ({ ...v, schedule_key: s.schedule_key })));
  return { query: q, schedules: q.data?.items ?? [], rows };
}

const createSchema = z.object({
  schedule_key: z.string().trim().min(1, "Enter a key").max(60, "At most 60 characters"),
  description: z.string().max(1000, "At most 1000 characters"),
});
const versionSchema = z.object({ copy_from: z.string(), description: z.string().max(1000, "At most 1000 characters") });
type CreateValues = z.infer<typeof createSchema>;
type VersionValues = z.infer<typeof versionSchema>;

type Pending = { kind: "bands"; row: VersionRow } | { kind: "activate"; row: VersionRow } | { kind: "retire"; row: VersionRow }
  | { kind: "newVersion"; schedule: TouSchedule } | { kind: "create" } | null;

export function TouSchedulesTab({ canManage }: { canManage: boolean }) {
  const api = useApi();
  const { query, schedules, rows } = useTouVersions();
  const [pending, setPending] = useState<Pending>(null);
  const close = () => setPending(null);
  const retire = useApiMutation<number, unknown>({
    mutationFn: (id) => api.schedules.tou.retire(id), invalidate: TOU_KEYS, successMessage: "The version was retired.", onSuccess: close,
  });

  const columns = [
    col<VersionRow>("Schedule", (v) => versionLabel(v)),
    col<VersionRow>("Status", (v) => <Badge tone={statusTone(v.status)}>{versionStatusLabel(v.status)}</Badge>),
    col<VersionRow>("Activated", (v) => (v.activated_at ? formatDateTime(v.activated_at) : "–")),
    col<VersionRow>("Description", (v) => v.description ?? ""),
    col<VersionRow>("Actions", (v) => {
      const a = versionActions(v.status, canManage);
      const name = versionLabel(v);
      return (
        <div className="flex flex-wrap gap-1">
          <Button variant="ghost" aria-label={`${a.editBands ? "Edit" : "View"} bands of ${name}`} onClick={() => setPending({ kind: "bands", row: v })}>
            {a.editBands ? "Edit bands" : "View bands"}
          </Button>
          {a.activate && <Button variant="ghost" aria-label={`Activate ${name}`} onClick={() => setPending({ kind: "activate", row: v })}>Activate</Button>}
          {a.retire && <Button variant="ghost" aria-label={`Retire ${name}`} onClick={() => { retire.clearError(); setPending({ kind: "retire", row: v }); }}>Retire</Button>}
        </div>
      );
    }),
  ];
  const scheduleColumns = [
    col<TouSchedule>("Schedule", (s) => s.schedule_key),
    col<TouSchedule>("Description", (s) => s.description ?? ""),
    col<TouSchedule>("Versions", (s) => s.versions.length),
    ...(canManage ? [col<TouSchedule>("Actions", (s) => (
      <Button variant="ghost" aria-label={`New version of ${s.schedule_key}`} onClick={() => setPending({ kind: "newVersion", schedule: s })}>New version</Button>
    ))] : []),
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-3xl text-sm text-slate-600">
          A TOU schedule divides the day into peak, off-peak and super off-peak bands. Each change is a new version: a draft is edited until it covers the day,
          then activated; an active version never changes and can be assigned to PBS. Retiring a version stops new assignments; existing assignments keep it.
          There are no default band times: every band is entered here.
        </p>
        {canManage && <Button onClick={() => setPending({ kind: "create" })}>New TOU schedule</Button>}
      </div>
      <QueryState query={query} isEmpty={() => schedules.length === 0} emptyMessage="No TOU schedules exist yet.">
        {() => (
          <>
            <DataTable data={schedules} columns={scheduleColumns} caption="TOU schedules" />
            <h3 className="pt-2 font-medium">Versions</h3>
            <DataTable data={rows} columns={columns} caption="TOU schedule versions" />
          </>
        )}
      </QueryState>

      {pending?.kind === "bands" && (
        <TouBandsDialog versionId={pending.row.id} label={versionLabel(pending.row)} editable={versionActions(pending.row.status, canManage).editBands} onClose={close} />
      )}
      {pending?.kind === "activate" && <ActivateDialog row={pending.row} onClose={close} />}
      {pending?.kind === "create" && <CreateDialog onClose={close} />}
      {pending?.kind === "newVersion" && <NewVersionDialog schedule={pending.schedule} onClose={close} />}
      <ConfirmDialog
        open={pending?.kind === "retire"} title="Retire version" danger confirmLabel="Retire"
        message={pending?.kind === "retire" ? `${versionLabel(pending.row)} will no longer be offered for new assignments. PBS already assigned to it keep it until their assignment is changed. This cannot be undone.` : ""}
        pending={retire.isPending} error={retire.formError} onCancel={close}
        onConfirm={() => pending?.kind === "retire" && retire.mutate(pending.row.id)}
      />
    </div>
  );
}

/** Asks the server for the coverage check first (a dry run that changes nothing), then activates only on confirmation. */
function ActivateDialog({ row, onClose }: { row: VersionRow; onClose: () => void }) {
  const api = useApi();
  const check = useQuery({ queryKey: [...TOU_PREFIX, "validate", row.id], queryFn: () => api.schedules.tou.validate(row.id), gcTime: 0, staleTime: 0 });
  const activate = useApiMutation<number, unknown>({
    mutationFn: (id) => api.schedules.tou.activate(id), invalidate: TOU_KEYS, successMessage: "The version is active and can now be assigned.", onSuccess: onClose,
  });
  const ready = check.data?.valid === true;
  return (
    <Dialog open title={`Activate ${versionLabel(row)}`} onClose={onClose}>
      <QueryState query={check}>
        {(v) => v.valid
          ? <Alert kind="success" title="Server check passed">Each day type covers the 24 hours exactly once.</Alert>
          : (
            <Alert kind="warning" title="This version cannot be activated yet">
              <ul className="list-disc pl-5">{v.problems.map((p, k) => <li key={k}>{describeProblem(p as BandProblem)}</li>)}</ul>
              <p className="mt-1">Edit the bands, then try again.</p>
            </Alert>
          )}
      </QueryState>
      <p className="mt-3 text-sm">Once active, the bands can never be changed. A later change needs a new version.</p>
      {activate.formError && <div className="mt-3"><Alert kind="error">{activate.formError}</Alert></div>}
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose} disabled={activate.isPending}>Cancel</Button>
        <Button disabled={!ready || activate.isPending} onClick={() => activate.mutate(row.id)}>{activate.isPending ? "Working…" : "Activate"}</Button>
      </div>
    </Dialog>
  );
}

function CreateDialog({ onClose }: { onClose: () => void }) {
  const api = useApi();
  const form = useForm<CreateValues>({ resolver: zodResolver(createSchema), defaultValues: { schedule_key: "", description: "" } });
  const save = useApiMutation<CreateValues, TouVersion>({
    mutationFn: (v) => api.schedules.tou.create({ schedule_key: v.schedule_key.trim(), description: v.description.trim() || null }),
    invalidate: TOU_KEYS, successMessage: "The schedule was created with an empty draft version 1. Add its bands next.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="New TOU schedule" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <TextField form={form} name="schedule_key" label="Key" hint="A short unique name, for example BREB-TARIFF-2027." />
      <TextAreaField form={form} name="description" label="Description (optional)" rows={2} />
    </FormDialog>
  );
}

function NewVersionDialog({ schedule, onClose }: { schedule: TouSchedule; onClose: () => void }) {
  const api = useApi();
  const form = useForm<VersionValues>({ resolver: zodResolver(versionSchema), defaultValues: { copy_from: "", description: "" } });
  const save = useApiMutation<VersionValues, TouVersion>({
    mutationFn: async (v) => {
      // Copying reads the chosen version's bands from the server; nothing is copied from this screen's memory.
      const bands = v.copy_from ? (await api.schedules.tou.version(Number(v.copy_from))).bands
        .map(({ day_type, category, start_minute, duration_minutes }) => ({ day_type, category, start_minute, duration_minutes })) : null;
      return api.schedules.tou.createVersion(schedule.id, { description: v.description.trim() || null, bands });
    },
    invalidate: TOU_KEYS, successMessage: (v) => `Draft version ${v.version_no} was created.`, onSuccess: onClose,
  });
  const options = [...schedule.versions].sort((a, b) => b.version_no - a.version_no)
    .map((v) => ({ value: String(v.id), label: `Copy the bands of v${v.version_no} (${versionStatusLabel(v.status).toLowerCase()})` }));
  return (
    <FormDialog open title={`New version of ${schedule.schedule_key}`} onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <p className="mb-3 text-sm text-slate-600">The new version starts as a draft. Existing versions and the PBS assigned to them are not changed.</p>
      <SelectField form={form} name="copy_from" label="Start from" options={options} placeholder="No bands (start empty)" />
      <TextAreaField form={form} name="description" label="Description (optional)" rows={2} />
    </FormDialog>
  );
}
