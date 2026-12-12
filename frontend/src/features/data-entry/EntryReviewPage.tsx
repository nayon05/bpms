import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/http";
import type { Entry } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { entryApprovalNote } from "../../lib/policy";
import { QueryState } from "../../components/feedback/QueryState";
import { DateRangeFields } from "../../components/forms/DateRangeFields";
import { EnumSelect } from "../../components/forms/EnumSelect";
import { Field } from "../../components/forms/Field";
import { HourRangeFields, type HourRange } from "../../components/forms/HourRangeFields";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Select } from "../../components/ui/Input";
import { ENTRY_STATUSES, LIMITS } from "../../contract/generated";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { labelMap, useFeeders, useGrids, useZones } from "../../hooks/useLookups";
import { PbsSelect } from "../../hooks/usePbs";
import { usePaging } from "../../hooks/usePaging";
import { addDays, checkRange, todayInTz } from "../../lib/dates";
import { bulkOptions, planBulk, transitionErrorHint } from "../../lib/entryReview";
import { formatMw } from "../../lib/format";
import { entryPeriodLabel } from "../../lib/operationalTime";
import { ACTION_LABELS, actionsFor, type ActionHint, type EntryAction } from "../../lib/workflow";
import { ActionDialog } from "./ActionDialog";
import { RevisionsDialog } from "./RevisionsDialog";

interface BulkRun { action: EntryAction; ok: number; skipped: number; failed: { entry: Entry; message: string }[] }

export function EntryReviewPage() {
  const api = useApi();
  const approvalNote = entryApprovalNote();
  const user = useCurrentUser();
  const { limit, offset, setOffset } = usePaging();
  const feeders = useFeeders();
  const grids = useGrids();
  // Zone is offered only to ALL-scope accounts: a PBS account has one Zone. The server scopes every list and every filter
  // only narrows (GET /entries), so a choice here can never widen what an account reads.
  const allScope = user?.scope === "ALL";
  const zones = useZones(allScope);
  const [zoneId, setZoneId] = useState<number | null>(null);
  const [pbsId, setPbsId] = useState<number | null>(null);
  const [gridId, setGridId] = useState<number | null>(null);
  const [feederId, setFeederId] = useState("");
  const [hours, setHours] = useState<HourRange>({ from: null, to: null });
  // A link may open the page on one status (e.g. the top-bar notification: ?status=SUBMITTED); junk is ignored.
  const [params] = useSearchParams();
  const linkedStatus = (ENTRY_STATUSES as readonly string[]).find((s) => s === params.get("status")) as (typeof ENTRY_STATUSES)[number] | undefined;
  const [status, setStatus] = useState<(typeof ENTRY_STATUSES)[number] | "">(linkedStatus ?? "");
  useEffect(() => { if (linkedStatus) setStatus(linkedStatus); }, [linkedStatus]);
  const [range, setRange] = useState({ from: addDays(todayInTz(), -6), to: todayInTz() });
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [action, setAction] = useState<{ entry: Entry; hint: ActionHint } | null>(null);
  const [history, setHistory] = useState<Entry | null>(null);
  const [bulkRun, setBulkRun] = useState<BulkRun | null>(null);
  const [progress, setProgress] = useState<string | null>(null);

  const rangeCheck = checkRange(range.from, range.to, LIMITS.hourlyReportMaxDays);
  const gridCodes = labelMap(grids.data, (g) => g.code);
  const feederLabels = labelMap(feeders.data, (f) => `${gridCodes.get(f.grid_id) ?? "?"} / ${f.code}`);
  const feederLabel = (id: number) => feederLabels.get(id) ?? `Feeder #${id}`;

  const query = useQuery({
    queryKey: ["entries", "review", zoneId, pbsId, gridId, feederId, hours.from, hours.to, status, range.from, range.to, limit, offset],
    enabled: rangeCheck.ok,
    placeholderData: keepPreviousData,
    queryFn: () => api.entries.list({
      zone_id: zoneId, pbs_id: pbsId, grid_id: gridId, feeder_id: feederId || null, hour_from: hours.from, hour_to: hours.to,
      status: status || null, date_from: range.from, date_to: range.to, limit, offset,
    }),
  });

  const selectedEntries = useMemo(() => (query.data?.items ?? []).filter((e) => selected.has(e.id)), [query.data, selected]);
  const options = bulkOptions(selectedEntries, user);
  const clearSelection = () => setSelected(new Set());
  /** Every filter change starts again at the first page with nothing selected, so a bulk action never covers hidden rows. */
  const refilter = (change: () => void) => { change(); setOffset(0); clearSelection(); };
  const feederOptions = (feeders.data ?? []).filter((f) => gridId === null || f.grid_id === gridId);
  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const bulk = useApiMutation<EntryAction, BulkRun>({
    mutationFn: async (act) => {
      const plan = planBulk(selectedEntries, act);
      const failed: BulkRun["failed"] = [];
      let ok = 0;
      for (const [i, entry] of plan.runnable.entries()) {
        setProgress(`${ACTION_LABELS[act]}: ${i + 1} of ${plan.runnable.length}\u2026`);
        try {
          await api.entries.transition(entry.id, { action: act, version: entry.version });
          ok++;
        } catch (e) {
          failed.push({ entry, message: e instanceof ApiError ? transitionErrorHint(e) : "Unexpected error" });
        }
      }
      return { action: act, ok, skipped: plan.skipped.length, failed };
    },
    invalidate: [["entries"], ["entry-grid"]],
    onSuccess: (r) => { setProgress(null); setBulkRun(r); clearSelection(); },
  });

  const columns = [
    col<Entry>("Select", (e) => <input type="checkbox" className="h-4 w-4" checked={selected.has(e.id)} onChange={() => toggle(e.id)} aria-label={`Select ${feederLabel(e.feeder_id)} ${e.entry_date} ${entryPeriodLabel(e)}`} />),
    col<Entry>("Date", (e) => e.entry_date), col<Entry>("Period", (e) => entryPeriodLabel(e)),
    col<Entry>("Feeder", (e) => feederLabel(e.feeder_id)),
    col<Entry>("Received", (e) => formatMw(e.received_from_grid_mw, 3)), col<Entry>("Local gen.", (e) => formatMw(e.local_generation_mw, 3)),
    col<Entry>("Load-shed", (e) => formatMw(e.loadshed_mw, 3)), col<Entry>("Loss", (e) => formatMw(e.loss_mw, 3)), col<Entry>("Demand*", (e) => `${formatMw(e.demand_mw, 3)}${e.demand_source === "ENTERED" ? " (entered)" : ""}`),
    col<Entry>("Status", (e) => <Badge tone={statusTone(e.status)}>{e.status}</Badge>),
    col<Entry>("Actions", (e) => (
      <div className="flex flex-wrap gap-1">
        {actionsFor(e.status, user).map((hint) => (
          <Button key={hint.action} variant="ghost" onClick={() => setAction({ entry: e, hint })}>{ACTION_LABELS[hint.action]}</Button>
        ))}
        <Button variant="ghost" onClick={() => setHistory(e)}>History</Button>
      </div>
    )),
  ];

  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Entry review</h1>
      {approvalNote && <Alert kind="info">{approvalNote}</Alert>}
      <div className="flex flex-wrap items-end gap-3">
        {allScope && (
          <div className="w-56">
            <Field id="r-zone" label="Zone">
              <Select id="r-zone" value={zoneId ?? ""} disabled={zones.isPending}
                onChange={(e) => { const v = e.target.value === "" ? null : Number(e.target.value); refilter(() => { setZoneId(v); setPbsId(null); }); }}>
                <option value="">All zones</option>
                {(zones.data ?? []).map((z) => <option key={z.id} value={z.id}>{z.code} – {z.name}</option>)}
              </Select>
            </Field>
          </div>
        )}
        <div className="w-56"><Field id="r-pbs" label="PBS"><PbsSelect id="r-pbs" allowAll zoneId={zoneId} value={pbsId} onChange={(v) => refilter(() => setPbsId(v))} /></Field></div>
        <div className="w-48">
          <Field id="r-grid" label="Grid">
            <Select id="r-grid" value={gridId ?? ""} disabled={grids.isPending}
              onChange={(e) => {
                const v = e.target.value === "" ? null : Number(e.target.value);
                refilter(() => { setGridId(v); if (v !== null && feeders.data?.find((f) => String(f.id) === feederId)?.grid_id !== v) setFeederId(""); });
              }}>
              <option value="">All grids</option>
              {(grids.data ?? []).map((g) => <option key={g.id} value={g.id}>{g.code} – {g.name}</option>)}
            </Select>
          </Field>
        </div>
        <div className="w-56">
          <Field id="r-feeder" label="Feeder">
            <Select id="r-feeder" value={feederId} onChange={(e) => { const v = e.target.value; refilter(() => setFeederId(v)); }}>
              <option value="">All</option>
              {feederOptions.map((f) => <option key={f.id} value={f.id}>{feederLabel(f.id)}</option>)}
            </Select>
          </Field>
        </div>
        <div className="flex gap-3 [&>*]:w-32"><HourRangeFields idPrefix="r" value={hours} onChange={(h) => refilter(() => setHours(h))} /></div>
        <div className="w-44"><Field id="r-status" label="Status"><EnumSelect id="r-status" value={status} options={ENTRY_STATUSES} placeholder="All" onChange={(v) => refilter(() => setStatus(v))} /></Field></div>
        <DateRangeFields idPrefix="r" from={range.from} to={range.to} maxDays={LIMITS.hourlyReportMaxDays} onChange={(r) => refilter(() => setRange(r))} />
      </div>
      <p className="text-xs text-slate-600">* Demand = local generation + received from grid + load shed + loss, calculated by the server (blank when any is missing). &ldquo;(entered)&rdquo; marks historical demand typed by an operator before this rule.</p>

      {selectedEntries.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded border border-blue-200 bg-blue-50 p-2 text-sm">
          <span>{selectedEntries.length} selected</span>
          {options.map((o) => (
            <Button key={o.action} variant="secondary" disabled={bulk.isPending} onClick={() => { setBulkRun(null); bulk.mutate(o.action); }}>
              {ACTION_LABELS[o.action]} ({o.runnable} of {o.of})
            </Button>
          ))}
          {options.length === 0 && <span className="text-slate-600">No bulk action is available for this selection (actions that need a reason are done one entry at a time).</span>}
          <Button variant="ghost" onClick={clearSelection}>Clear</Button>
        </div>
      )}
      {progress && <p role="status" className="text-sm">{progress}</p>}
      {bulk.formError && <Alert kind="error">{bulk.formError}</Alert>}
      {bulkRun && (
        <Alert kind={bulkRun.failed.length > 0 ? "warning" : "success"} title={`${ACTION_LABELS[bulkRun.action]} result`}>
          <p>{bulkRun.ok} done{bulkRun.skipped ? `, ${bulkRun.skipped} skipped (not applicable)` : ""}{bulkRun.failed.length ? `, ${bulkRun.failed.length} failed` : ""}.</p>
          {bulkRun.failed.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {bulkRun.failed.map((f) => <li key={f.entry.id}>{feederLabel(f.entry.feeder_id)} {f.entry.entry_date} {entryPeriodLabel(f.entry)}: {f.message}</li>)}
            </ul>
          )}
        </Alert>
      )}

      {!rangeCheck.ok ? <Alert kind="warning">{rangeCheck.error}</Alert> : (
        <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage="No entries match these filters.">
          {(p) => (
            <>
              <DataTable data={p.items} columns={columns} caption="Hourly entries and their workflow status" />
              <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={(o) => { setOffset(o); clearSelection(); }} />
            </>
          )}
        </QueryState>
      )}

      {action && <ActionDialog entry={action.entry} hint={action.hint} feederLabel={feederLabel(action.entry.feeder_id)} onClose={() => setAction(null)} />}
      {history && <RevisionsDialog entry={history} feederLabel={feederLabel(history.feeder_id)} onClose={() => setHistory(null)} />}
    </div>
  );
}
