import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useBlocker } from "react-router-dom";
import { ApiError } from "../../api/http";
import { fetchAllPages } from "../../api/pagination";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input, Select, Textarea } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { labelMap, useFeeders, useGrids } from "../../hooks/useLookups";
import { PbsSelect, usePbsList } from "../../hooks/usePbs";
import { isValidDay, todayInTz } from "../../lib/dates";
import { formatHourLabel } from "../../lib/format";
import {
  applyEdits, blockedDemandEdits, buildGridModel, chunk, HOURS, editKey, editsAfterSave, mergeBulk, pasteIntoEdits, planSubmissions, revertEdit, withEdit, withoutField,
  type Edits, type SaveSummary,
} from "../../lib/entryGrid";
import { buildBulkItems, isFutureDate, MEASURE_FIELDS, type BulkEntryItem, type MeasureField } from "../../lib/entryValidation";
import {
  closedReason, countLateItems, lateReasonProblem, MAX_LATE_REASON, MIN_LATE_REASON, opensAtLabel, isStandardGrid, periodForColumn, stateOfColumn, supportsGrid, toWireItems,
} from "../../lib/operationalTime";
import { availableMeasures, DEMAND_DISABLED_NOTICE } from "../../lib/policy";
import { usePolicy } from "../../hooks/usePolicy";
import { can, PERM } from "../../lib/permissions";
import { EntryGridTable } from "./EntryGridTable";
import { ImportDialog } from "./ImportDialog";
import { SaveSummaryPanel, type SubmitSummary } from "./SaveSummaryPanel";

const MEASURE_LABELS: Record<MeasureField, string> = {
  received_from_grid_mw: "Received from grid (MW)",
  local_generation_mw: "Local generation (MW)",
  loadshed_mw: "Load-shedding (MW)",
  demand_mw: "Demand (MW) \u2013 operator-entered, not official demand",
  loss_mw: "System loss (MW) \u2013 transformer, line and other losses",
};
const EMPTY_EDITS: Edits = {};

export function EntryGridPage() {
  const api = useApi();
  const user = useCurrentUser();
  const pbsList = usePbsList();
  const feeders = useFeeders();
  const grids = useGrids();
  const policy = usePolicy();
  const measures = availableMeasures(policy, MEASURE_FIELDS);

  const [pbsChoice, setPbsChoice] = useState<number | null>(null);
  const [date, setDate] = useState(todayInTz());
  const [field, setField] = useState<MeasureField>("received_from_grid_mw");
  const [edits, setEdits] = useState<Edits>(EMPTY_EDITS);
  // If the server's policy removes the measure being edited (demand switched off), move to one that is offered.
  useEffect(() => {
    if (!measures.includes(field)) setField(measures[0] ?? "received_from_grid_mw");
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `measures` is derived from policy.allowDemandEntry
  }, [policy.allowDemandEntry]);
  const [saved, setSaved] = useState<SaveSummary | null>(null);
  const [submitted, setSubmitted] = useState<SubmitSummary | null>(null);
  const [pasteNote, setPasteNote] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [pendingChange, setPendingChange] = useState<(() => void) | null>(null);
  const [lateReason, setLateReason] = useState("");

  const pbsId = pbsChoice ?? pbsList.data?.items[0]?.id ?? null;
  const dateOk = isValidDay(date);
  const future = dateOk && isFutureDate(date);
  const ready = pbsId !== null && dateOk;

  const assignments = useQuery({
    queryKey: ["entry-grid", "assignments", pbsId, date],
    enabled: ready,
    queryFn: () => fetchAllPages((offset, limit) => api.assignments.list({ pbs_id: pbsId, as_of: date, offset, limit })),
  });
  const entries = useQuery({
    queryKey: ["entry-grid", "entries", pbsId, date],
    enabled: ready,
    queryFn: () => fetchAllPages((offset, limit) => api.entries.list({ pbs_id: pbsId, date_from: date, date_to: date, offset, limit })),
  });

  // The schedule decides which periods are open and which are late; the server re-checks every write at save time.
  const effective = useQuery({
    queryKey: ["entry-grid", "effective", pbsId, date],
    enabled: ready,
    retry: false,
    refetchInterval: 60_000,           // periods open and windows close as time passes
    queryFn: () => api.operationalTime.effective({ pbs_id: pbsId, on: date }),
  });
  const scheduleMissing = effective.error instanceof ApiError && effective.error.code === "operational_schedule_missing";
  const schedule = effective.data;
  const scheduleReady = !!schedule && supportsGrid(schedule.schedule, schedule.periods);
  // one column per period of the operational day (Task 10): 24, 48 or 96, labelled as the server labels them
  const columns = scheduleReady ? schedule.periods.length : HOURS;
  const hourInfo = useMemo(() => {
    if (!schedule) return undefined;
    return (h: number) => ({
      closed: closedReason(periodForColumn(schedule.periods, h), schedule.schedule.timezone),
      late: stateOfColumn(schedule.periods, h) === "ENDED_LATE",
    });
  }, [schedule]);
  const columnLabel = (col: number) => (scheduleReady ? periodForColumn(schedule.periods, col)?.label : undefined) ?? formatHourLabel(col);

  const gridCodes = labelMap(grids.data, (g) => g.code);
  const feederLabels = labelMap(feeders.data, (f) => `${gridCodes.get(f.grid_id) ?? "?"} / ${f.code}`);
  const feederLabel = (id: number) => feederLabels.get(id) ?? `Feeder #${id}`;

  const feederIds = useMemo(
    () => [...new Set((assignments.data?.items ?? []).map((a) => a.feeder_id))].sort((a, b) => feederLabel(a).localeCompare(feederLabel(b))),
    // feederLabel changes identity every render; the label map content is what matters
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [assignments.data, feeders.data, grids.data],
  );
  const model = useMemo(() => buildGridModel(feederIds, entries.data?.items ?? [], columns), [feederIds, entries.data, columns]);
  const built = useMemo(
    () => buildBulkItems(date, applyEdits(model.rows, edits), model.rows, { allowDemand: policy.allowDemandEntry, columns }),
    [date, model, edits, policy.allowDemandEntry, columns],
  );
  const dirty = built.items.length > 0 || built.errors.length > 0;
  const lateCount = scheduleReady && schedule ? countLateItems(built.items, schedule.periods) : 0;
  const reasonProblem = lateCount > 0 ? lateReasonProblem(lateReason) : null;
  const errorMap = useMemo(() => new Map(built.errors.map((e) => [editKey(e.feederId, e.hour, e.field), e.message])), [built.errors]);

  // Unsaved work is never lost silently: in-app navigation and page unloads both ask first.
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (!dirty) return;
    const handler = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  function guarded(apply: () => void) {
    if (dirty) setPendingChange(() => apply);
    else apply();
  }
  const resetView = () => { setEdits(EMPTY_EDITS); setSaved(null); setSubmitted(null); setPasteNote(null); setLateReason(""); };

  const save = useApiMutation<{ items: BulkEntryItem[]; lateReason?: string }, SaveSummary>({
    mutationFn: async ({ items, lateReason: reason }) => {
      if (!schedule || !scheduleReady) throw new Error("The entry schedule is not loaded");
      const standard = isStandardGrid(schedule.schedule);
      const chunks = chunk(items, policy.bulkChunk);
      const responses = [];
      // the grid's columns become periods named the way the server accepts on this PBS's grid (an hour only on 00:00/60)
      for (const c of chunks) responses.push(await api.entries.bulk(toWireItems(c, schedule.periods, standard), reason));      // sequential: at most policy.bulkChunk items per request (the server's BULK_ENTRY_MAX_ITEMS)
      return mergeBulk(responses, chunks);
    },
    invalidate: [["entry-grid"]],
    onSuccess: (summary) => { setSaved(summary); setEdits((prev) => editsAfterSave(prev, summary.rejected)); },
  });

  const submitDay = useApiMutation<void, SubmitSummary>({
    mutationFn: async () => {
      // Fresh data first: versions must be current or the server answers 409.
      const fresh = await fetchAllPages((offset, limit) => api.entries.list({ pbs_id: pbsId, date_from: date, date_to: date, offset, limit }));
      const plan = planSubmissions(fresh.items);
      const failed: SubmitSummary["failed"] = [];
      let ok = 0;
      for (const item of plan.toSubmit) {
        try {
          await api.entries.transition(item.id, { action: "SUBMIT", version: item.version });
          ok++;
        } catch (e) {
          failed.push({ feederId: item.feederId, hour: item.hour, message: e instanceof ApiError ? e.message : "Unexpected error" });
        }
      }
      return { submitted: ok, skippedEmpty: plan.skippedEmpty, alreadySubmitted: plan.alreadySubmitted, failed };
    },
    invalidate: [["entry-grid"]],
    onSuccess: (s) => setSubmitted(s),
  });

  const canSubmit = can(user, PERM.ENTRIES_SUBMIT);
  const canSave = dirty && built.errors.length === 0 && built.items.length > 0 && !future && scheduleReady && reasonProblem === null && !save.isPending;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Hourly entry</h1>
      <Card>
        <div className="flex flex-wrap items-end gap-4">
          <div className="w-64"><Field id="pbs" label="PBS"><PbsSelect id="pbs" value={pbsId} onChange={(v) => guarded(() => { setPbsChoice(v); resetView(); })} /></Field></div>
          <Field id="entry-date" label="Date" error={!dateOk ? "Enter a valid date" : undefined}>
            <Input id="entry-date" type="date" value={date} aria-invalid={!dateOk} onChange={(e) => guarded(() => { setDate(e.target.value); resetView(); })} />
          </Field>
          <div className="w-80">
            <Field id="measure" label="Measure to edit">
              <Select id="measure" value={field} onChange={(e) => setField(e.target.value as MeasureField)}>
                {measures.map((f) => <option key={f} value={f}>{MEASURE_LABELS[f]}</option>)}
              </Select>
            </Field>
          </div>
          <div className="mb-3 flex gap-2">
            <Button disabled={!canSave} onClick={() => { setSaved(null); setSubmitted(null); save.mutate({ items: built.items, lateReason: lateCount > 0 ? lateReason : undefined }); }}>{save.isPending ? "Saving\u2026" : `Save drafts${built.items.length ? ` (${built.items.length})` : ""}`}</Button>
            <Button variant="secondary" disabled={!dirty} onClick={resetView}>Discard edits</Button>
            <Button variant="secondary" onClick={() => setImportOpen(true)}>Import CSV</Button>
            {canSubmit && (
              <Button variant="secondary" disabled={dirty || future || submitDay.isPending || !ready} onClick={() => { setSaved(null); setSubmitted(null); submitDay.mutate(); }}>
                {submitDay.isPending ? "Submitting\u2026" : "Submit day for approval"}
              </Button>
            )}
          </div>
        </div>
        <p className="text-xs text-slate-600">
          Arrow keys and Enter move between cells, Esc reverts a cell, and you can paste a block copied from a spreadsheet (periods across, feeders down).
          Greyed cells are no longer drafts and change only through the approval workflow. {dirty && !canSubmit ? "" : dirty ? "Save before submitting." : ""}
        </p>
      </Card>

      {future && <Alert kind="warning" title="Future date">Entries cannot be made for a date that has not started yet (business time, Asia/Dhaka).</Alert>}
      {ready && scheduleMissing && (
        <Alert kind="warning" title="No operational schedule">
          No operational schedule applies to this PBS on {date}, so entries cannot be made. A Super Admin must assign one (Administration, Operational schedules).
        </Alert>
      )}
      {ready && effective.isError && !scheduleMissing && <Alert kind="error" title="Could not load the entry schedule">{effective.error instanceof Error ? effective.error.message : "Unexpected error"}</Alert>}
      {schedule && !scheduleReady && <Alert kind="warning" title="Schedule not supported here yet">The server's schedule for this PBS and date is not one the grid can display (an unknown profile or an incomplete day), so entry is disabled.</Alert>}
      {scheduleReady && schedule && (
        <p className="text-xs text-slate-600">
          Schedule {schedule.schedule.schedule_key} v{schedule.schedule.version_no}: {schedule.periods.length} periods of {schedule.schedule.period_minutes} minutes from {schedule.schedule.day_start}{schedule.schedule.period_convention === "ENDING" ? ", labelled by their end" : ""}. A period opens when it has ended; values entered more than {schedule.schedule.grace_minutes} minutes
          after that are late and need a reason. Server time (Asia/Dhaka) {opensAtLabel(schedule.server_time, schedule.schedule.timezone)}.
        </p>
      )}
      {lateCount > 0 && (
        <Card>
          <Field id="late-reason" label="Reason for late entry" error={reasonProblem && lateReason.length > 0 ? reasonProblem : undefined}>
            <Textarea id="late-reason" rows={2} maxLength={MAX_LATE_REASON + 100} value={lateReason} aria-required="true" onChange={(e) => setLateReason(e.target.value)} />
          </Field>
          <p className="text-xs text-slate-600">
            {lateCount} value(s) are for periods whose entry window has closed. The reason is saved with those entries and their history; on-time values do not use it. Use {MIN_LATE_REASON} to {MAX_LATE_REASON} characters.
          </p>
        </Card>
      )}
      {!policy.allowDemandEntry && <Alert kind="info">{DEMAND_DISABLED_NOTICE}</Alert>}
      {blockedDemandEdits(edits, policy.allowDemandEntry) > 0 && (
        <Alert kind="warning" title="Demand values will not be saved">
          {blockedDemandEdits(edits, policy.allowDemandEntry)} typed demand value(s) will not be saved because demand entry is switched off on this server.{" "}
          <button type="button" className="underline" onClick={() => setEdits((prev) => withoutField(prev, "demand_mw"))}>Discard them</button>
        </Alert>
      )}
      {field === "demand_mw" && <Alert kind="info">Demand is stored exactly as entered. Its official definition has not been approved, so reports label it as operator-entered.</Alert>}
      {field === "loss_mw" && <Alert kind="info">System loss covers transformer, line and other network losses. A new entry starts at 0 MW; enter a positive value where a loss is measured. Entries recorded before loss was introduced show a dash (not recorded), never 0.</Alert>}
      {built.errors.length > 0 && (
        <Alert kind="error" title="Some values are not valid">
          <ul className="list-disc pl-5">{built.errors.slice(0, 8).map((e) => <li key={editKey(e.feederId, e.hour, e.field)}>{feederLabel(e.feederId)}, {columnLabel(e.hour)} – {e.message}</li>)}</ul>
          {built.errors.length > 8 && <p>…and {built.errors.length - 8} more.</p>}
        </Alert>
      )}
      {entries.data?.truncated && <Alert kind="error" title="Not everything could be loaded">Too many entries to display for this day. Narrow the selection before editing; saving is disabled to avoid acting on partial data.</Alert>}
      {pasteNote && <Alert kind="info">{pasteNote}</Alert>}
      {save.formError && <Alert kind="error" title="Could not save">{save.formError}{save.requestId && <p className="text-xs">Reference: {save.requestId}</p>}</Alert>}
      {submitDay.formError && <Alert kind="error" title="Could not submit">{submitDay.formError}</Alert>}
      <SaveSummaryPanel saved={saved} submitted={submitted} feederLabel={feederLabel} columnLabel={columnLabel} />

      {!ready ? <Alert kind="info">Choose a PBS and a valid date.</Alert> : (
        <QueryState query={assignments} isEmpty={(a) => a.items.length === 0} emptyMessage="No feeders are assigned to this PBS on this date.">
          {() => (
            <QueryState query={entries}>
              {() => (
                <EntryGridTable
                  model={model} edits={edits} field={field} measureLabel={MEASURE_LABELS[field]} feederLabel={feederLabel}
                  frozen={future || !!entries.data?.truncated || !scheduleReady} errors={errorMap} hourInfo={hourInfo} columnLabel={columnLabel}
                  onEdit={(feederId, hour, text) => setEdits((prev) => withEdit(prev, model.rows, feederId, hour, field, text))}
                  onRevert={(feederId, hour) => setEdits((prev) => revertEdit(prev, feederId, hour, field))}
                  onPaste={(row, hour, text) => {
                    const r = pasteIntoEdits(edits, model.rows, model.meta, { row, hour }, field, text, model.columns);
                    setEdits(r.edits);
                    setPasteNote(`Pasted ${r.applied} value(s)${r.skipped ? `; ${r.skipped} skipped (read-only or outside the grid)` : ""}.`);
                  }}
                />
              )}
            </QueryState>
          )}
        </QueryState>
      )}

      <ImportDialog
        open={importOpen}
        onClose={() => setImportOpen(false)}
        feeders={feeders.data ?? []}
        gridCodes={gridCodes}
        allowDemand={policy.allowDemandEntry}
        chunkSize={policy.bulkChunk}
      />
      <ConfirmDialog
        open={pendingChange !== null} title="Discard unsaved changes?" danger confirmLabel="Discard and continue"
        message="You have edits that are not saved. Changing the PBS or date will discard them."
        onCancel={() => setPendingChange(null)} onConfirm={() => { pendingChange?.(); setPendingChange(null); }}
      />
      <ConfirmDialog
        open={blocker.state === "blocked"} title="Leave this page?" danger confirmLabel="Leave and discard"
        message="You have edits that are not saved."
        onCancel={() => blocker.reset?.()} onConfirm={() => blocker.proceed?.()}
      />
    </div>
  );
}
