import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { AssignMissingResult, OperationalSchedule, OperationalVersion, PbsScheduleAssignment } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { labelMap, useAllPbs } from "../../hooks/useLookups";
import { usePaging } from "../../hooks/usePaging";
import { OPERATIONAL_PROFILE } from "../../contract/generated";
import { isValidDay } from "../../lib/dates";
import { dayStartOptions, describeProfile } from "../../lib/operationalTime";
import { formatDate } from "../../lib/format";
import { can, PERM } from "../../lib/permissions";
import { SelectField, TextAreaField, TextField } from "../master-data/fields";
import { CoverageCard } from "./CoverageCard";
import { GraceCard } from "./GraceCard";

const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "Use a valid date").refine(isValidDay, "Use a valid date");
const optionalDay = z.union([z.literal(""), day]);
const order = (v: { effective_from: string; effective_to?: string }, ctx: z.RefinementCtx) => {
  if (v.effective_to && v.effective_from && v.effective_to < v.effective_from) {
    ctx.addIssue({ code: "custom", path: ["effective_to"], message: "The end date must not be before the start date" });
  }
};
const createSchema = z.object({ pbs_id: z.string().min(1, "Choose a PBS"), schedule_version_id: z.string().min(1, "Choose a schedule version"), effective_from: day, effective_to: optionalDay }).superRefine(order);
const changeSchema = z.object({
  pbs_id: z.string().min(1, "Choose a PBS"), schedule_version_id: z.string().min(1, "Choose a schedule version"), effective_from: day,
  reason: z.string().trim().min(3, "Give a reason (at least 3 characters)").max(500),
});
const missingSchema = z.object({ schedule_version_id: z.string().min(1, "Choose a schedule version"), effective_from: day });
const scheduleSchema = z.object({
  schedule_key: z.string().trim().min(1, "Give the schedule a key").max(60), description: z.string().max(1000),
});
const versionSchema = z.object({
  schedule_id: z.string().min(1, "Choose a schedule"), period_minutes: z.string().min(1, "Choose a period length"),
  day_start: z.string().min(1, "Choose when the operational day starts"), period_convention: z.string().min(1, "Choose how periods are labelled"),
  description: z.string().max(1000),
}).superRefine((v, ctx) => {
  if (v.period_minutes && v.day_start && !dayStartOptions(Number(v.period_minutes)).includes(v.day_start)) {
    ctx.addIssue({ code: "custom", path: ["day_start"], message: "The day must start on the period grid (a multiple of the period length after midnight)" });
  }
});
type ScheduleValues = z.infer<typeof scheduleSchema>;
type VersionValues = z.infer<typeof versionSchema>;
type CreateValues = z.infer<typeof createSchema>;
type ChangeValues = z.infer<typeof changeSchema>;
type MissingValues = z.infer<typeof missingSchema>;

type Dialog = "create" | "change" | "missing" | "schedule" | "version" | null;
const KEYS = [["schedules"]];

/** Operational schedules and which PBS works under which one. Reading needs schedules:read; every change needs schedules:manage (Super Admin). */
export function SchedulesPage() {
  const api = useApi();
  const user = useCurrentUser();
  const canManage = can(user, PERM.SCHEDULES_MANAGE);
  const { limit, offset, setOffset } = usePaging();
  const [pbsFilter, setPbsFilter] = useState("");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [deleting, setDeleting] = useState<PbsScheduleAssignment | null>(null);
  const [missingResult, setMissingResult] = useState<AssignMissingResult[] | null>(null);

  const pbs = useAllPbs();
  const pbsLabels = labelMap(pbs.data, (p) => p.code);
  const schedules = useQuery({ queryKey: ["schedules", "versions"], queryFn: () => api.schedules.list({ limit: 200 }) });
  const versions: OperationalVersion[] = (schedules.data?.items ?? []).flatMap((s) => s.versions);
  const keyById = new Map((schedules.data?.items ?? []).map((s) => [s.id, s.schedule_key]));
  const versionLabel = (v: OperationalVersion) => `${keyById.get(v.schedule_id) ?? "?"} v${v.version_no}`;
  const versionLabels = new Map(versions.map((v) => [v.id, versionLabel(v)]));

  const assignments = useQuery({
    queryKey: ["schedules", "assignments", limit, offset, pbsFilter],
    queryFn: () => api.schedules.assignments.list({ limit, offset, pbs_id: pbsFilter || null }),
    placeholderData: keepPreviousData,
  });
  const remove = useApiMutation<PbsScheduleAssignment, void>({
    mutationFn: (a) => api.schedules.assignments.remove(a.id), invalidate: KEYS, successMessage: "The assignment was deleted.", onSuccess: () => setDeleting(null),
  });

  const versionColumns = [
    col<OperationalVersion>("Schedule", (v) => versionLabel(v)),
    col<OperationalVersion>("Time zone", (v) => v.timezone),
    col<OperationalVersion>("Day starts", (v) => v.day_start),
    col<OperationalVersion>("Period", (v) => `${v.period_minutes} min, labelled by its ${v.period_convention === "ENDING" ? "end" : "start"} time`),
    col<OperationalVersion>("Late entries", (v) => (v.late_entry_policy === "ALLOW_REASON" ? "Allowed with a reason" : v.late_entry_policy)),
  ];
  const columns = [
    col<PbsScheduleAssignment>("PBS", (a) => pbsLabels.get(a.pbs_id) ?? `#${a.pbs_id}`),
    col<PbsScheduleAssignment>("Schedule", (a) => versionLabels.get(a.schedule_version_id) ?? `version #${a.schedule_version_id}`),
    col<PbsScheduleAssignment>("Effective from", (a) => formatDate(a.effective_from)),
    col<PbsScheduleAssignment>("Effective to (inclusive)", (a) => (a.effective_to ? formatDate(a.effective_to) : "Open-ended")),
    ...(canManage ? [col<PbsScheduleAssignment>("Actions", (a) => (
      <Button variant="ghost" onClick={() => { remove.clearError(); setDeleting(a); }}>Delete</Button>
    ))] : []),
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold">Operational schedules</h1>
        {canManage && (
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => setDialog("schedule")}>New schedule</Button>
            <Button variant="secondary" onClick={() => setDialog("version")}>New schedule version</Button>
            <Button variant="secondary" onClick={() => { setMissingResult(null); setDialog("missing"); }}>Assign to PBS without a schedule</Button>
            <Button variant="secondary" onClick={() => setDialog("create")}>Add assignment</Button>
            <Button onClick={() => setDialog("change")}>Change a PBS schedule</Button>
          </div>
        )}
      </div>
      <p className="text-sm text-slate-600">
        A schedule fixes how a PBS's day is divided into periods and when entry opens and becomes late. Entries cannot be made for a PBS and date that has no schedule.
        A new assignment must start after today; the only exception is the first assignment of a PBS that has no entries yet. Started assignments are history and are
        ended with a change, never edited. Dates are inclusive. A schedule version may use 15, 30 or 60-minute periods, any day start on that grid and
        labels by start or end time; it applies to a PBS from the start of the assignment's first day. When the new day starts earlier than the old one,
        the old day's last periods are replaced by the new schedule and are entered under the new day.
      </p>

      <GraceCard canManage={canManage} />

      <CoverageCard />

      <section aria-labelledby="versions-h" className="space-y-2">
        <h2 id="versions-h" className="font-medium">Schedule versions (read-only; versions never change once created)</h2>
        <QueryState query={schedules} isEmpty={() => versions.length === 0} emptyMessage="No schedules exist.">
          {() => <DataTable data={versions} columns={versionColumns} caption="Operational schedule versions" />}
        </QueryState>
      </section>

      <section aria-labelledby="assign-h" className="space-y-2">
        <h2 id="assign-h" className="font-medium">PBS assignments</h2>
        <div className="w-64">
          <Field id="s-pbs" label="PBS">
            <Select id="s-pbs" value={pbsFilter} onChange={(e) => { setPbsFilter(e.target.value); setOffset(0); }}>
              <option value="">All</option>
              {(pbs.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}
            </Select>
          </Field>
        </div>
        <QueryState query={assignments} isEmpty={(p) => p.total === 0} emptyMessage="No assignments yet. Without one, no entries can be made.">
          {(p) => (
            <>
              <DataTable data={p.items} columns={columns} caption="PBS operational schedule assignments" />
              <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
            </>
          )}
        </QueryState>
      </section>

      {dialog === "schedule" && <ScheduleDialog onClose={() => setDialog(null)} />}
      {dialog === "version" && <VersionDialog schedules={schedules.data?.items ?? []} onClose={() => setDialog(null)} />}
      {dialog === "create" && <CreateDialog versions={versions} versionLabel={versionLabel} onClose={() => setDialog(null)} />}
      {dialog === "change" && <ChangeDialog versions={versions} versionLabel={versionLabel} onClose={() => setDialog(null)} />}
      {dialog === "missing" && (
        <MissingDialog
          versions={versions} versionLabel={versionLabel} result={missingResult} pbsLabels={pbsLabels}
          onDone={setMissingResult} onClose={() => { setDialog(null); setMissingResult(null); }}
        />
      )}
      <ConfirmDialog
        open={deleting !== null} title="Delete assignment" danger confirmLabel="Delete"
        message="Only an assignment that has not started yet can be deleted. A started assignment is history: end it with a change instead."
        pending={remove.isPending} error={remove.formError} onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </div>
  );
}

interface DialogProps { versions: OperationalVersion[]; versionLabel: (v: OperationalVersion) => string; onClose: () => void }

function useOptions(versions: OperationalVersion[], versionLabel: (v: OperationalVersion) => string) {
  const pbs = useAllPbs();
  return {
    pbsOptions: (pbs.data ?? []).map((p) => ({ value: String(p.id), label: `${p.code} \u2013 ${p.name}` })),
    versionOptions: versions.map((v) => ({ value: String(v.id), label: versionLabel(v) })),
  };
}

function CreateDialog({ versions, versionLabel, onClose }: DialogProps) {
  const api = useApi();
  const { pbsOptions, versionOptions } = useOptions(versions, versionLabel);
  const form = useForm<CreateValues>({ resolver: zodResolver(createSchema), defaultValues: { pbs_id: "", schedule_version_id: "", effective_from: "", effective_to: "" } });
  const save = useApiMutation<CreateValues, unknown>({
    mutationFn: (v) => api.schedules.assignments.create({
      pbs_id: Number(v.pbs_id), schedule_version_id: Number(v.schedule_version_id), effective_from: v.effective_from, effective_to: v.effective_to || null,
    }),
    invalidate: KEYS, successMessage: "The assignment was added.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="Add assignment" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <SelectField form={form} name="pbs_id" label="PBS" options={pbsOptions} />
      <SelectField form={form} name="schedule_version_id" label="Schedule version" options={versionOptions} />
      <TextField form={form} name="effective_from" label="Effective from" type="date" hint="Must be after today, except for a PBS's first assignment when it has no entries." />
      <TextField form={form} name="effective_to" label="Effective to (inclusive)" type="date" hint="Leave empty for open-ended." />
    </FormDialog>
  );
}

function ChangeDialog({ versions, versionLabel, onClose }: DialogProps) {
  const api = useApi();
  const { pbsOptions, versionOptions } = useOptions(versions, versionLabel);
  const form = useForm<ChangeValues>({ resolver: zodResolver(changeSchema), defaultValues: { pbs_id: "", schedule_version_id: "", effective_from: "", reason: "" } });
  const save = useApiMutation<ChangeValues, unknown>({
    mutationFn: (v) => api.schedules.assignments.change({
      pbs_id: Number(v.pbs_id), schedule_version_id: Number(v.schedule_version_id), effective_from: v.effective_from, reason: v.reason.trim(),
    }),
    invalidate: KEYS, successMessage: "The schedule was changed.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="Change a PBS schedule" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <p className="mb-3 text-sm text-slate-600">The current assignment ends the day before the new one starts; history is kept and entries already made keep the schedule they were recorded under.</p>
      <SelectField form={form} name="pbs_id" label="PBS" options={pbsOptions} />
      <SelectField form={form} name="schedule_version_id" label="New schedule version" options={versionOptions} />
      <TextField form={form} name="effective_from" label="Effective from" type="date" hint="Must be after today." />
      <TextAreaField form={form} name="reason" label="Reason" rows={2} />
    </FormDialog>
  );
}

function MissingDialog({ versions, versionLabel, result, pbsLabels, onDone, onClose }: DialogProps & {
  result: AssignMissingResult[] | null; pbsLabels: ReadonlyMap<number, string>; onDone: (r: AssignMissingResult[]) => void;
}) {
  const api = useApi();
  const { versionOptions } = useOptions(versions, versionLabel);
  const form = useForm<MissingValues>({ resolver: zodResolver(missingSchema), defaultValues: { schedule_version_id: "", effective_from: "" } });
  const save = useApiMutation<MissingValues, AssignMissingResult[]>({
    mutationFn: (v) => api.schedules.assignments.assignMissing({ schedule_version_id: Number(v.schedule_version_id), effective_from: v.effective_from }),
    invalidate: KEYS, onSuccess: onDone,
  });
  const created = (result ?? []).filter((r) => r.outcome === "CREATED").length;
  const skipped = (result ?? []).filter((r) => r.outcome !== "CREATED");
  return (
    <FormDialog open title="Assign a schedule to every PBS without one" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <p className="mb-3 text-sm text-slate-600">PBS that already have a schedule are not touched. Each PBS is judged on its own: one that cannot be assigned is listed afterwards with the reason.</p>
      <SelectField form={form} name="schedule_version_id" label="Schedule version" options={versionOptions} />
      <TextField form={form} name="effective_from" label="Effective from" type="date" />
      {result && (
        <Alert kind={skipped.length > 0 ? "warning" : "success"} title="Result">
          <p>{created} assigned, {skipped.length} skipped.</p>
          {skipped.length > 0 && <ul className="mt-1 list-disc pl-5">{skipped.map((r) => <li key={r.pbs_id}>{pbsLabels.get(r.pbs_id) ?? `#${r.pbs_id}`}: {r.message ?? r.code ?? "skipped"}</li>)}</ul>}
        </Alert>
      )}
    </FormDialog>
  );
}

function ScheduleDialog({ onClose }: { onClose: () => void }) {
  const api = useApi();
  const form = useForm<ScheduleValues>({ resolver: zodResolver(scheduleSchema), defaultValues: { schedule_key: "", description: "" } });
  const save = useApiMutation<ScheduleValues, unknown>({
    mutationFn: (v) => api.schedules.create({ schedule_key: v.schedule_key.trim(), description: v.description.trim() || null }),
    invalidate: KEYS, successMessage: "The schedule was created. Add a version to define its periods.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="New operational schedule" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <TextField form={form} name="schedule_key" label="Key" hint="A short unique name, for example HALF-HOURLY-0600." />
      <TextAreaField form={form} name="description" label="Description (optional)" rows={2} />
    </FormDialog>
  );
}

function VersionDialog({ schedules, onClose }: { schedules: OperationalSchedule[]; onClose: () => void }) {
  const api = useApi();
  const form = useForm<VersionValues>({
    resolver: zodResolver(versionSchema),
    defaultValues: { schedule_id: "", period_minutes: "60", day_start: "00:00", period_convention: "BEGINNING", description: "" },
  });
  const minutes = Number(form.watch("period_minutes"));
  const preview = describeProfile(form.watch("day_start"), minutes, form.watch("period_convention"));
  const save = useApiMutation<VersionValues, unknown>({
    mutationFn: (v) => api.schedules.createVersion(Number(v.schedule_id), {
      timezone: OPERATIONAL_PROFILE.timezone, day_start: v.day_start, period_minutes: Number(v.period_minutes),
      period_convention: v.period_convention, grace_minutes: OPERATIONAL_PROFILE.scheduleGraceMinutes,
      late_entry_policy: OPERATIONAL_PROFILE.lateEntryPolicies[0], description: v.description.trim() || null,
    }),
    invalidate: KEYS, successMessage: "The version was created. Assign it to a PBS from a future day to use it.", onSuccess: onClose,
  });
  return (
    <FormDialog open title="New schedule version" onClose={onClose} onSubmit={() => void form.handleSubmit((v) => save.mutate(v))()} pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <p className="mb-3 text-sm text-slate-600">
        A version never changes once created. Time zone {OPERATIONAL_PROFILE.timezone}; the grace period is the global setting above; late entries need a reason.
      </p>
      <SelectField form={form} name="schedule_id" label="Schedule" options={schedules.map((s) => ({ value: String(s.id), label: s.schedule_key }))} />
      <SelectField form={form} name="period_minutes" label="Period length" options={OPERATIONAL_PROFILE.periodMinutes.map((m) => ({ value: String(m), label: `${m} minutes` }))} />
      <SelectField form={form} name="day_start" label="Operational day starts at" options={dayStartOptions(minutes).map((t) => ({ value: t, label: t }))} />
      <SelectField form={form} name="period_convention" label="Periods are labelled by" options={[
        { value: "BEGINNING", label: "Their start time (00:00 = 00:00-01:00)" }, { value: "ENDING", label: "Their end time (01:00 = 00:00-01:00)" },
      ]} />
      <TextAreaField form={form} name="description" label="Description (optional)" rows={2} />
      {preview && <p className="text-sm text-slate-700" aria-live="polite">{preview}</p>}
    </FormDialog>
  );
}
