// Hourly entry (HE-1): one row per feeder x period, grouped PBS -> Grid -> feeder, every measure in its own column and demand
// calculated. A REB account (ALL scope) works one Zone at a time with collapsible PBS sections; a PBS account works one Grid of
// its own PBS at a time. Scope is decided by the server; the filters only narrow it. Plan: docs/reports/hourly-entry-redesign-plan.md.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useBlocker, useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/http";
import { fetchAllPages } from "../../api/pagination";
import type { EntrySummaryPbs } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input, Select, Textarea } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { useFeeders, useGrids, useZones, labelMap } from "../../hooks/useLookups";
import { usePbsList } from "../../hooks/usePbs";
import { usePolicy } from "../../hooks/usePolicy";
import { isValidDay } from "../../lib/dates";
import { chunk, mergeBulk, planSubmissions, type SaveSummary } from "../../lib/entryGrid";
import {
  buildRowItems, FEEDERS_PER_PAGE, hasRowEdits, HOUR_OPTIONS, initialChoice, lateEditCount, latestEndedHour, MAX_ROWS_DRAWN, pasteIntoRows,
  planDrawing, readEntryFilters, rememberKey, rowEditsAfterSave, rowKey, serverNowMs, STATUS_FILTERS, withRowEdit,
  type EntryRow, type RowEdits, type RowSaveItem, type StatusFilter,
} from "../../lib/entryRows";
import { DEMAND_DERIVED_NOTE, isFutureDate } from "../../lib/entryValidation";
import { lateReasonProblem, MAX_LATE_REASON, MIN_LATE_REASON, opensAtLabel } from "../../lib/operationalTime";
import { can, PERM } from "../../lib/permissions";
import { readIdPreference, writeIdPreference } from "../../lib/uiPreference";
import { ImportDialog } from "./ImportDialog";
import { PbsEntrySection, type GridView } from "./PbsEntrySection";
import { SaveSummaryPanel, type SubmitSummary } from "./SaveSummaryPanel";

const EMPTY: RowEdits = {};

interface SubmitTarget { pbs: EntrySummaryPbs; feederIds: ReadonlySet<number>; feederCodes: ReadonlyMap<number, string> }

export function EntryGridPage() {
  const api = useApi();
  const user = useCurrentUser();
  const policy = usePolicy();
  const tz = policy.businessTimezone;
  const reb = user?.scope === "ALL";
  const [params] = useSearchParams();

  // Initial filters: a link (Missing data "Enter") wins; otherwise the latest ended hour of today, the remembered Zone or Grid.
  const [initial] = useState(() => {
    const link = readEntryFilters(params);
    const fromLink = link.date !== null || link.pbs !== null || link.grid !== null || link.feeder !== null || link.hourFrom !== null;
    const latest = latestEndedHour(Date.now(), tz);
    return {
      link, fromLink,
      date: link.date ?? latest.day,
      hourFrom: fromLink ? link.hourFrom : latest.hour,
      hourTo: fromLink ? (link.hourTo ?? link.hourFrom) : latest.hour,
    };
  });
  const [zone, setZone] = useState<number | null>(reb ? initial.link.zone : null);
  const [pbsFilter, setPbsFilter] = useState<number | null>(reb ? initial.link.pbs : null);
  const [grid, setGrid] = useState<number | null>(initial.link.grid);
  const [feeder, setFeeder] = useState<number | null>(initial.link.feeder);
  const [date, setDate] = useState(initial.date);
  const [hourFrom, setHourFrom] = useState<number | null>(initial.hourFrom);
  const [hourTo, setHourTo] = useState<number | null>(initial.hourTo);
  const [status, setStatus] = useState<StatusFilter>(initial.link.status ?? "ALL");
  const [edits, setEdits] = useState<RowEdits>(EMPTY);
  const [lateReason, setLateReason] = useState("");
  const [openPbs, setOpenPbs] = useState<Readonly<Record<number, boolean>>>({});
  const [openGrid, setOpenGrid] = useState<Readonly<Record<string, boolean>>>({});
  const [pages, setPages] = useState<Readonly<Record<string, number>>>({});
  const [saved, setSaved] = useState<SaveSummary<RowSaveItem> | null>(null);
  const [submitted, setSubmitted] = useState<SubmitSummary | null>(null);
  const [pasteNote, setPasteNote] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [pendingChange, setPendingChange] = useState<(() => void) | null>(null);
  const [tick, setTick] = useState(() => Date.now());
  useEffect(() => { const t = window.setInterval(() => setTick(Date.now()), 30_000); return () => window.clearInterval(t); }, []);

  const zones = useZones(reb);
  const pbsList = usePbsList();
  const feeders = useFeeders();
  const grids = useGrids();
  const zoneKey = user ? rememberKey(user.id, "zone") : null;
  const gridKey = user ? rememberKey(user.id, "grid") : null;

  // REB: the Zone comes from a link's PBS, else the remembered one (only while it still exists), else a single Zone.
  const zoneInit = useRef(false);
  useEffect(() => {
    if (!reb || zoneInit.current || zone !== null || !zones.data || !pbsList.data) return;
    zoneInit.current = true;
    const fromPbs = initial.link.pbs !== null ? pbsList.data.items.find((p) => p.id === initial.link.pbs)?.zone_id ?? null : null;
    setZone(fromPbs ?? initialChoice(zoneKey === null ? null : readIdPreference(zoneKey), zones.data.map((z) => z.id)));
  }, [reb, zone, zones.data, pbsList.data, initial.link.pbs, zoneKey]);

  const dateOk = isValidDay(date);
  const future = dateOk && isFutureDate(date, tz);
  const summary = useQuery({
    queryKey: ["entry-grid", "summary", reb ? zone : null, reb ? pbsFilter : null, date, hourFrom, hourTo],
    enabled: dateOk && (!reb || zone !== null),
    refetchInterval: 60_000,                                              // periods open and deadlines pass as time goes on
    queryFn: () => api.entries.summary({
      zone_id: reb ? zone : null, pbs_id: reb ? pbsFilter : null, on: date, hour_from: hourFrom, hour_to: hourTo,
    }),
  });
  const data = summary.data;

  // PBS account: one Grid at a time; the remembered Grid only while it still feeds the PBS, a single Grid chosen for the user.
  const gridOptions = useMemo(() => {
    const seen = new Map<number, { id: number; code: string; name: string }>();
    for (const p of data?.pbs ?? []) for (const g of p.grids) seen.set(g.grid_id, { id: g.grid_id, code: g.grid_code, name: g.grid_name });
    return [...seen.values()].sort((a, b) => a.code.localeCompare(b.code));
  }, [data]);
  useEffect(() => {
    if (reb || !data || (grid !== null && gridOptions.some((g) => g.id === grid))) return;
    setGrid(initialChoice(gridKey === null ? null : readIdPreference(gridKey), gridOptions.map((g) => g.id)));
  }, [reb, data, grid, gridOptions, gridKey]);

  // What is shown: PBS -> Grid -> feeders after the Grid and feeder filters.
  const sections = useMemo(() => {
    if (!data || (!reb && grid === null)) return [];
    const narrowed = grid !== null || feeder !== null;
    return data.pbs.map((p) => ({
      pbs: p,
      grids: p.grids
        .filter((g) => grid === null || g.grid_id === grid)
        .map((g) => ({ ...g, feeders: feeder === null ? g.feeders : g.feeders.filter((f) => f.feeder_id === feeder) }))
        .filter((g) => g.feeders.length > 0),
    })).filter((s) => !narrowed || s.grids.length > 0);
  }, [data, reb, grid, feeder]);
  const multi = reb && sections.length > 1;
  const isPbsOpen = (id: number) => !reb || (openPbs[id] ?? !multi);
  const gKey = (pbsId: number, gridId: number) => `${pbsId}|${gridId}`;
  const isGridOpen = (pbsId: number, gridId: number) => !reb || (openGrid[gKey(pbsId, gridId)] ?? !multi);

  // The row ceiling: open sections in page order, sized by their current feeder page x selected periods.
  const drawing = useMemo(() => planDrawing(
    sections.flatMap((s) => (isPbsOpen(s.pbs.pbs_id) ? s.grids : [])
      .filter((g) => isGridOpen(s.pbs.pbs_id, g.grid_id))
      .map((g) => {
        const key = gKey(s.pbs.pbs_id, g.grid_id);
        const page = Math.min(pages[key] ?? 0, Math.max(0, Math.ceil(g.feeders.length / FEEDERS_PER_PAGE) - 1));
        return { key, rows: Math.min(FEEDERS_PER_PAGE, g.feeders.length - page * FEEDERS_PER_PAGE) * s.pbs.periods.length };
      })),
    MAX_ROWS_DRAWN,
  // eslint-disable-next-line react-hooks/exhaustive-deps -- isPbsOpen/isGridOpen read openPbs/openGrid/multi, listed here
  ), [sections, openPbs, openGrid, multi, pages]);

  // Edits: kept across collapsing, paging and filter changes (same date), all sent on save.
  const operationalDate = data?.on ?? date;
  const built = useMemo(() => buildRowItems(edits, operationalDate), [edits, operationalDate]);
  const dirty = hasRowEdits(edits);
  const nowMs = data ? serverNowMs(data.server_time, summary.dataUpdatedAt, tick) : tick;
  const lateCount = lateEditCount(edits, nowMs);
  const reasonProblem = lateCount > 0 ? lateReasonProblem(lateReason) : null;
  const visibleKeys = useMemo(() => {
    const keys = new Set<string>();
    for (const s of sections) for (const g of s.grids) {
      const key = gKey(s.pbs.pbs_id, g.grid_id);
      if (!drawing.drawn.has(key)) continue;
      const page = pages[key] ?? 0;
      for (const f of g.feeders.slice(page * FEEDERS_PER_PAGE, (page + 1) * FEEDERS_PER_PAGE)) for (const p of s.pbs.periods) keys.add(rowKey(f.feeder_id, p.start_at));
    }
    return keys;
  }, [sections, drawing, pages]);
  const hiddenEdits = Object.keys(edits).filter((k) => !visibleKeys.has(k)).length;
  const feederCodes = useMemo(() => {
    const m = new Map<number, string>();
    for (const p of data?.pbs ?? []) for (const g of p.grids) for (const f of g.feeders) m.set(f.feeder_id, f.feeder_code);
    return m;
  }, [data]);
  const keyLabel = (key: string) => {
    const [fid, ms] = key.split("@");
    return `${feederCodes.get(Number(fid)) ?? `Feeder #${fid}`}, ${opensAtLabel(new Date(Number(ms)).toISOString(), tz)}`;
  };

  // Unsaved work is never lost silently: in-app navigation, page unloads and date changes ask first.
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (!dirty) return;
    const handler = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);
  const clearResults = () => { setSaved(null); setSubmitted(null); setPasteNote(null); };
  function guarded(apply: () => void) {
    if (dirty) setPendingChange(() => () => { apply(); setEdits(EMPTY); setLateReason(""); clearResults(); });
    else { apply(); clearResults(); }
  }

  const save = useApiMutation<{ items: RowSaveItem[]; reason?: string }, SaveSummary<RowSaveItem>>({
    mutationFn: async ({ items, reason }) => {
      const chunks = chunk(items, policy.bulkChunk);
      const responses = [];
      for (const c of chunks) responses.push(await api.entries.bulk(c, reason));      // sequential, at most the server's limit each
      return mergeBulk(responses, chunks);
    },
    invalidate: [["entry-grid"]],
    onSuccess: (s) => { setSaved(s); setEdits((prev) => rowEditsAfterSave(prev, s.rejected)); },
  });

  const submit = useApiMutation<SubmitTarget[], SubmitSummary>({
    mutationFn: async (targets) => {
      const out: SubmitSummary = { submitted: 0, skippedEmpty: 0, alreadySubmitted: 0, failed: [] };
      for (const t of targets) {
        // fresh versions first, or the server answers 409; only the drafts in view (filters and chosen hours)
        const starts = new Map(t.pbs.periods.map((p) => [Date.parse(p.start_at), p.label]));
        const fresh = await fetchAllPages((offset, limit) => api.entries.list({ pbs_id: t.pbs.pbs_id, date_from: date, date_to: date, offset, limit }));
        const inView = fresh.items.filter((e) => t.feederIds.has(e.feeder_id) && !!e.period_start_at && starts.has(Date.parse(e.period_start_at)));
        const plan = planSubmissions(inView);
        out.skippedEmpty += plan.skippedEmpty;
        out.alreadySubmitted += plan.alreadySubmitted;
        for (const item of plan.toSubmit) {
          try {
            await api.entries.transition(item.id, { action: "SUBMIT", version: item.version });
            out.submitted++;
          } catch (e) {
            const entry = inView.find((x) => x.id === item.id);
            const when = entry?.period_start_at ? starts.get(Date.parse(entry.period_start_at)) : undefined;
            out.failed.push({ label: `${t.pbs.pbs_code}, ${t.feederCodes.get(item.feederId) ?? item.feederId}, ${when ?? "?"}`, message: e instanceof ApiError ? e.message : "Unexpected error" });
          }
        }
      }
      return out;
    },
    invalidate: [["entry-grid"]],
    onSuccess: (s) => setSubmitted(s),
  });

  const canSubmit = can(user, PERM.ENTRIES_SUBMIT);
  const targetOf = (s: (typeof sections)[number]): SubmitTarget => ({
    pbs: s.pbs,
    feederIds: new Set(s.grids.flatMap((g) => g.feeders.map((f) => f.feeder_id))),
    feederCodes: new Map(s.grids.flatMap((g) => g.feeders.map((f) => [f.feeder_id, f.feeder_code] as const))),
  });
  const draftsOf = (s: (typeof sections)[number]) => s.grids.reduce((n, g) => n + (g.counts?.draft ?? 0), 0);
  const openSections = sections.filter((s) => isPbsOpen(s.pbs.pbs_id));
  const draftsInView = openSections.reduce((n, s) => n + draftsOf(s), 0);
  const busy = save.isPending || submit.isPending;
  const canSave = dirty && built.errors.length === 0 && built.items.length > 0 && !future && reasonProblem === null && !busy;
  const pbsOfZone = (pbsList.data?.items ?? []).filter((p) => p.zone_id === zone);
  const zoneName = (id: number) => zones.data?.find((z) => z.id === id)?.name ?? null;
  const feederOptions = sections.flatMap((s) => s.grids.flatMap((g) => g.feeders.map((f) => ({
    id: f.feeder_id, label: multi ? `${f.feeder_code} (${s.pbs.pbs_code})` : f.feeder_code,
  }))));

  const onEdit = (row: EntryRow, field: Parameters<typeof withRowEdit>[2], text: string) =>
    setEdits((prev) => withRowEdit(prev, { key: row.key, feederId: row.feederId, period: row.period, base: row.base }, field, text));
  const onPaste = (rows: readonly EntryRow[], rowIndex: number, field: Parameters<typeof withRowEdit>[2], text: string) => {
    const r = pasteIntoRows(rows, edits, { row: rowIndex, field }, text);
    setEdits(r.edits);
    setPasteNote(`Pasted ${r.applied} value(s)${r.skipped ? `; ${r.skipped} skipped (read-only or outside the table)` : ""}.`);
  };
  const ownPbs = pbsList.data?.items.find((p) => p.id === user?.pbs_id);
  const hourValue = (h: number | null) => (h === null ? "" : String(h));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-xl font-semibold">Hourly entry</h1>
        <span className="text-sm text-slate-600">
          {reb ? "One Zone at a time: all its PBS or one." : "Your PBS, one Grid at a time."}
        </span>
      </div>

      <Card>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-3">
          {reb ? (
            <>
              <Field id="entry-zone" label="Zone (required)">
                <Select id="entry-zone" value={zone ?? ""} aria-required="true" disabled={zones.isPending}
                  onChange={(e) => { const v = e.target.value === "" ? null : Number(e.target.value); guarded(() => { setZone(v); setPbsFilter(null); setGrid(null); setFeeder(null); setOpenPbs({}); setOpenGrid({}); setPages({}); if (zoneKey !== null) writeIdPreference(zoneKey, v); }); }}>
                  <option value="" disabled>Choose a zone…</option>
                  {(zones.data ?? []).map((z) => <option key={z.id} value={z.id}>{z.code} – {z.name}</option>)}
                </Select>
              </Field>
              <Field id="entry-pbs" label="PBS">
                <Select id="entry-pbs" value={pbsFilter ?? ""} disabled={zone === null}
                  onChange={(e) => { const v = e.target.value === "" ? null : Number(e.target.value); setPbsFilter(v); setGrid(null); setFeeder(null); setPages({}); clearResults(); }}>
                  <option value="">All PBS in this zone</option>
                  {pbsOfZone.map((p) => <option key={p.id} value={p.id}>{p.code} – {p.name}</option>)}
                </Select>
              </Field>
            </>
          ) : (
            <Field id="entry-own-pbs" label="PBS (from your account)">
              <Input id="entry-own-pbs" readOnly value={ownPbs ? `${ownPbs.code} – ${ownPbs.name}` : data?.pbs[0]?.pbs_code ?? ""} />
            </Field>
          )}
          <Field id="entry-grid" label={reb ? "Grid" : "Grid (required)"}>
            <Select id="entry-grid" value={grid ?? ""} aria-required={!reb} disabled={!data}
              onChange={(e) => { const v = e.target.value === "" ? null : Number(e.target.value); setGrid(v); setFeeder(null); setPages({}); clearResults(); if (!reb && gridKey !== null) writeIdPreference(gridKey, v); }}>
              {reb ? <option value="">All grids</option> : <option value="" disabled>Choose a grid…</option>}
              {gridOptions.map((g) => <option key={g.id} value={g.id}>{g.code} – {g.name}</option>)}
            </Select>
          </Field>
          <Field id="entry-feeder" label="Feeder">
            <Select id="entry-feeder" value={feeder ?? ""} disabled={feederOptions.length === 0 && feeder === null}
              onChange={(e) => { setFeeder(e.target.value === "" ? null : Number(e.target.value)); clearResults(); }}>
              <option value="">All feeders</option>
              {feederOptions.map((f) => <option key={f.id} value={f.id}>{f.label}</option>)}
            </Select>
          </Field>
          <Field id="entry-date" label="Date" error={!dateOk ? "Enter a valid date" : undefined}>
            <Input id="entry-date" type="date" value={date} aria-invalid={!dateOk}
              onChange={(e) => { const v = e.target.value; guarded(() => setDate(v)); }} />
          </Field>
          <Field id="entry-hour-from" label="Hour">
            <Select id="entry-hour-from" value={hourValue(hourFrom)}
              onChange={(e) => { const v = e.target.value === "" ? null : Number(e.target.value); setHourFrom(v); setHourTo(v); clearResults(); }}>
              <option value="">Whole day</option>
              {HOUR_OPTIONS.map((h) => <option key={h.value} value={h.value}>{h.label}</option>)}
            </Select>
          </Field>
          <Field id="entry-hour-to" label="Up to hour">
            <Select id="entry-hour-to" value={hourValue(hourTo)} disabled={hourFrom === null}
              onChange={(e) => { setHourTo(Number(e.target.value)); clearResults(); }}>
              {hourFrom === null && <option value="">Whole day</option>}
              {HOUR_OPTIONS.map((h) => <option key={h.value} value={h.value}>{h.label}</option>)}
            </Select>
          </Field>
          <Field id="entry-status" label="Status">
            <Select id="entry-status" value={status} onChange={(e) => setStatus(e.target.value as StatusFilter)}>
              {STATUS_FILTERS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </Select>
          </Field>
        </div>
      </Card>

      <div className="sticky top-0 z-20 space-y-2 border-b border-slate-200 bg-slate-50/95 py-2 backdrop-blur">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
            {data && (
              <span>
                {reb ? `${sections.length} PBS in view, ${openSections.length} open` : `${sections[0]?.grids[0]?.feeders.length ?? 0} feeders`}
                {" · "}{hourFrom === null ? "whole day" : hourFrom === hourTo ? `hour ${HOUR_OPTIONS[hourFrom]?.label}` : `hours ${HOUR_OPTIONS[hourFrom]?.label} to ${HOUR_OPTIONS[hourTo ?? hourFrom]?.label}`}
                {" · "}{drawing.total} rows on screen (limit {MAX_ROWS_DRAWN})
                {dirty ? ` · ${Object.keys(edits).length} unsaved${hiddenEdits ? ` (${hiddenEdits} not shown)` : ""}` : ""}
              </span>
            )}
            <Button variant="ghost" onClick={() => { const l = latestEndedHour(tick, tz); guarded(() => { setDate(l.day); setHourFrom(l.hour); setHourTo(l.hour); }); }}>Latest ended hour</Button>
            <Button variant="ghost" onClick={() => { setHourFrom(null); setHourTo(null); clearResults(); }}>Whole day</Button>
            {multi && <Button variant="ghost" onClick={() => { setOpenPbs(Object.fromEntries(sections.map((s) => [s.pbs.pbs_id, false]))); setOpenGrid({}); }}>Collapse all</Button>}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button disabled={!canSave} onClick={() => { clearResults(); save.mutate({ items: built.items, ...(lateCount > 0 ? { reason: lateReason } : {}) }); }}>
              {save.isPending ? "Saving…" : `Save drafts${built.items.length ? ` (${built.items.length})` : ""}`}
            </Button>
            <Button variant="secondary" disabled={!dirty} onClick={() => { setEdits(EMPTY); setLateReason(""); clearResults(); }}>Discard edits</Button>
            <Button variant="secondary" onClick={() => setImportOpen(true)}>Import CSV</Button>
            {canSubmit && (
              <Button variant="secondary" disabled={dirty || future || busy || draftsInView === 0}
                onClick={() => { clearResults(); submit.mutate(openSections.map(targetOf)); }}>
                {submit.isPending ? "Submitting…" : `Submit drafts in view${draftsInView ? ` (${draftsInView})` : ""}`}
              </Button>
            )}
          </div>
        </div>
        {multi && openSections.length > 1 && (
          <nav aria-label="Jump to an open PBS" className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span className="text-slate-600">Jump to:</span>
            {openSections.map((s) => <a key={s.pbs.pbs_id} className="text-blue-800 underline" href={`#entry-pbs-${s.pbs.pbs_id}`}>{s.pbs.pbs_code}</a>)}
          </nav>
        )}
      </div>

      <p className="rounded border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600">
        {data && <>Server time {opensAtLabel(data.server_time, tz)} (Asia/Dhaka). </>}
        A period opens when it has ended; values entered after its grace deadline are late and need a reason. Each PBS keeps its own
        schedule, so its periods and deadlines are its own. {DEMAND_DERIVED_NOTE} Arrow Up/Down and Enter move between rows, Esc restores
        the saved value, and a block copied from a spreadsheet pastes across the measures and down the rows.
      </p>

      {future && <Alert kind="warning" title="Future date">Entries cannot be made for a date that has not started yet (business time, Asia/Dhaka).</Alert>}
      {lateCount > 0 && (
        <Card>
          <Field id="late-reason" label="Reason for late entry" error={reasonProblem && lateReason.length > 0 ? reasonProblem : undefined}>
            <Textarea id="late-reason" rows={2} maxLength={MAX_LATE_REASON + 100} value={lateReason} aria-required="true" onChange={(e) => setLateReason(e.target.value)} />
          </Field>
          <p className="text-xs text-slate-600">
            {lateCount} edited row(s) are for periods whose entry window has closed. The reason is saved with those entries and their history; on-time values do not use it. Use {MIN_LATE_REASON} to {MAX_LATE_REASON} characters.
          </p>
        </Card>
      )}
      {built.errors.length > 0 && (
        <Alert kind="error" title="Some values are not valid">
          <ul className="list-disc pl-5">{built.errors.slice(0, 8).map((e) => <li key={`${e.key}:${e.field}`}>{keyLabel(e.key)} – {e.message}</li>)}</ul>
          {built.errors.length > 8 && <p>…and {built.errors.length - 8} more.</p>}
        </Alert>
      )}
      {pasteNote && <Alert kind="info">{pasteNote}</Alert>}
      {save.formError && <Alert kind="error" title="Could not save">{save.formError}{save.requestId && <p className="text-xs">Reference: {save.requestId}</p>}</Alert>}
      {submit.formError && <Alert kind="error" title="Could not submit">{submit.formError}</Alert>}
      <SaveSummaryPanel saved={saved} submitted={submitted} itemLabel={(i: RowSaveItem) => keyLabel(rowKey(i.feeder_id, i.period_start_at))} />

      {!dateOk ? <Alert kind="info">Enter a valid date.</Alert>
        : reb && zone === null ? (
          <Card>
            <h2 className="text-lg font-semibold">Choose a Zone to start</h2>
            <p className="mt-1 max-w-2xl text-sm text-slate-700">
              Hourly entry works one Zone at a time. Pick a Zone above; you can then enter for all its PBS or for one. The page remembers
              your last Zone on this device. To see where values are missing across all Zones, use Reports, Missing data: each row there
              has an Enter link back to this page.
            </p>
          </Card>
        ) : (
          <QueryState query={summary}>
            {() => (!reb && grid === null ? (
              gridOptions.length === 0
                ? <Alert kind="info">No feeders are assigned to your PBS on this date.</Alert>
                : (
                  <Card>
                    <h2 className="text-lg font-semibold">Choose a Grid to start</h2>
                    <p className="mt-1 text-sm text-slate-700">Your PBS takes power from {gridOptions.length} Grids on this date. Pick one above; the page remembers it on this device.</p>
                  </Card>
                )
            ) : sections.length === 0 ? (
              <Alert kind="info">{reb ? "No PBS of this Zone has a feeder matching these filters on this date." : "No feeder matches these filters on this date."}</Alert>
            ) : (
              <div className="space-y-6">
                {sections.map((s) => {
                  const views: GridView[] = s.grids.map((g) => {
                    const key = gKey(s.pbs.pbs_id, g.grid_id);
                    return { grid: g, key, open: isGridOpen(s.pbs.pbs_id, g.grid_id), page: pages[key] ?? 0, held: drawing.held.has(key) };
                  });
                  const feederSet = new Set(s.grids.flatMap((g) => g.feeders.map((f) => f.feeder_id)));
                  const unsaved = Object.values(edits).filter((e) => feederSet.has(e.feederId)).length;
                  return (
                    <PbsEntrySection
                      key={s.pbs.pbs_id} pbs={s.pbs} zoneName={zoneName(s.pbs.zone_id)} grids={views} withHeader={reb}
                      open={isPbsOpen(s.pbs.pbs_id)} onToggle={() => setOpenPbs((o) => ({ ...o, [s.pbs.pbs_id]: !isPbsOpen(s.pbs.pbs_id) }))}
                      onToggleGrid={(key) => setOpenGrid((o) => ({ ...o, [key]: !(o[key] ?? !multi) }))}
                      onPage={(key, page) => setPages((p) => ({ ...p, [key]: page }))}
                      date={operationalDate} edits={edits} unsaved={unsaved} status={status} frozen={future} timezone={tz}
                      maxRows={MAX_ROWS_DRAWN} perPage={FEEDERS_PER_PAGE} draftCount={draftsOf(s)} canSubmit={canSubmit}
                      submitDisabled={dirty || future || busy} onSubmit={() => { clearResults(); submit.mutate([targetOf(s)]); }}
                      onEdit={onEdit} onPaste={onPaste}
                    />
                  );
                })}
              </div>
            ))}
          </QueryState>
        )}

      <ImportDialog open={importOpen} onClose={() => setImportOpen(false)} feeders={feeders.data ?? []} gridCodes={labelMap(grids.data, (g) => g.code)} chunkSize={policy.bulkChunk} />
      <ConfirmDialog
        open={pendingChange !== null} title="Discard unsaved changes?" danger confirmLabel="Discard and continue"
        message="You have edits that are not saved. Changing the date or the Zone will discard them."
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
