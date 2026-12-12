import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { CompletenessRow, DailyRow, DataQualityRow, HourlyRow, LateRow, MissingRow, MonthlyRow, PeriodRow, TouMeta } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { DateRangeFields } from "../../components/forms/DateRangeFields";
import { Field } from "../../components/forms/Field";
import { HourRangeFields } from "../../components/forms/HourRangeFields";
import { PlaceFilterFields } from "../../components/forms/PlaceFilterFields";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Alert } from "../../components/feedback/Alert";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { Select } from "../../components/ui/Input";
import { TabPanel, Tabs } from "../../components/ui/Tabs";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { usePaging } from "../../hooks/usePaging";
import { addDays, checkRange, todayInTz } from "../../lib/dates";
import {
  COMPLETENESS_COLUMNS, DAILY_COLUMNS, exportQuery, forHourWindow, HOURLY_COLUMNS, maxDaysFor, LATE_COLUMNS, MISSING_COLUMNS, MONTHLY_COLUMNS, PERIOD_COLUMNS, QUALITY_COLUMNS, reportQuery,
  rowsHaveHourWindow, touColumns, touQuery, type Entity, type Grain, type HourWindow, type TouGrain,
} from "../../lib/reports";
import { isEmptyPlace, NO_PLACE, type Place } from "../../lib/place";
import { defaultReportState, readReportState, writeReportState, type GroupBy, type ReportState, type ReportTab } from "../../lib/reportUrl";
import { WarningList } from "../../components/feedback/Alert";
import { policyCaption } from "../../lib/eligibility";
import { canConfigureEligibility } from "../../lib/eligibility";
import { EligibilityCard } from "./EligibilityCard";
import { StatusChecks } from "./StatusChecks";
import { col } from "../../components/tables/DataTable";
import { enterLinkFor } from "../../lib/entryRows";
import { can, PERM, type ScopeKind } from "../../lib/permissions";
import { columnsFor, DataTable, ExportButton, FileExportButtons, MetaNotes } from "./ReportTable";

const TABS = [
  { id: "entity", label: "PBS / Grid / Zone" }, { id: "tou", label: "Time of use" }, { id: "completeness", label: "Completeness" },
  { id: "missing", label: "Missing data" }, { id: "quality", label: "Data quality" }, { id: "late", label: "Late entries" },
] as const satisfies readonly { id: ReportTab; label: string }[];
const LATE_NONE_TICKED = "None ticked: Late entries counts every status (lateness is about when values were recorded, not approval).";

/** What the totals of a non-ALL account cover (the server sums only the feeders of the PBS it may read). */
function scopeCaption(scope: ScopeKind | undefined): string | null {
  if (scope === "PBS") return "Grid and Zone figures include only your PBS's feeders.";
  if (scope === "GRANTED") return "Figures include only the feeders of the PBS granted to you.";
  return null;
}

export function ReportsPage() {
  // REP-2: every filter lives in the URL (bookmarkable, shareable); a change always returns to the first page.
  const [params, setParams] = useSearchParams();
  const defaults = useMemo(() => defaultReportState({ from: addDays(todayInTz(), -6), to: todayInTz() }), []);
  const state = readReportState(params, defaults);
  const { range, statuses, entity, grain, touGrain, groupBy, place, hours } = state;
  const update = (change: Partial<ReportState>) =>
    setParams((p) => { const next = writeReportState(p, { ...state, ...change }, defaults); next.delete("offset"); return next; }, { replace: true });
  const user = useCurrentUser();
  // REP-2-Q2: Late entries shows operators' late reasons (entry data), so it needs entries:read as well; the server refuses
  // it (403) to anyone else. A Late entries address opened without that permission shows the first tab instead.
  const seesLate = can(user, PERM.ENTRIES_READ);
  const tabs = seesLate ? TABS : TABS.filter((t) => t.id !== "late");
  const tab: ReportTab = state.tab === "late" && !seesLate ? "entity" : state.tab;
  const filtered = !isEmptyPlace(place) || hours.from !== null;
  const caption = scopeCaption(user?.scope);

  const kind: Grain | "SUMMARY" | "TOU" = tab === "entity" ? grain : tab === "tou" ? "TOU" : "SUMMARY";
  const limit = maxDaysFor(kind);
  const check = checkRange(range.from, range.to, limit);
  const common = { range, statuses, place, hours };

  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Reports</h1>
      <Card>
        <div className="space-y-3">
          <div className="flex flex-wrap items-end gap-4">
            <DateRangeFields idPrefix="rep" from={range.from} to={range.to} maxDays={limit} onChange={(r) => update({ range: r })} />
            <StatusChecks value={statuses} onChange={(v) => update({ statuses: v })} noneTicked={tab === "late" ? LATE_NONE_TICKED : undefined} />
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <PlaceFilterFields idPrefix="rep" value={place} onChange={(p: Place) => update({ place: p })} />
            <div className="flex gap-3 [&>*]:w-32"><HourRangeFields idPrefix="rep" value={hours} onChange={(h) => update({ hours: h })} /></div>
            <Button variant="secondary" disabled={!filtered} onClick={() => update({ place: NO_PLACE, hours: { from: null, to: null } })}>Clear filters</Button>
          </div>
          <p className="text-xs text-slate-600">
            {filtered ? "Showing the report for the filters above." : "No filters: everything you may read."}{" "}
            {hours.from !== null && "Averages, maximums, the highest demand and completeness cover the selected hours only. "}
            {caption}
          </p>
        </div>
      </Card>
      <Tabs tabs={tabs} active={tab} onChange={(id) => update({ tab: id as ReportTab })} label="Report type" />
      {!check.ok && <Alert kind="warning">{check.error}</Alert>}

      <TabPanel id="entity" active={tab}>
        <div className="mb-3 flex flex-wrap gap-3">
          <Field id="rep-entity" label="Report on">
            <Select id="rep-entity" value={entity} onChange={(e) => update({ entity: e.target.value as Entity })}>
              <option value="pbs">PBS</option><option value="grids">Grid</option><option value="zones">Zone</option><option value="feeders">Feeder</option>
            </Select>
          </Field>
          <Field id="rep-grain" label="Detail">
            <Select id="rep-grain" value={grain} onChange={(e) => update({ grain: e.target.value as Grain })}>
              <option value="DAILY">Daily (average, maximum, peak demand)</option><option value="MONTHLY">Monthly</option><option value="HOURLY">Hourly</option>
              <option value="PERIOD">Whole period (one row each)</option>
            </Select>
          </Field>
        </div>
        <EntityReport enabled={tab === "entity" && check.ok} entity={entity} grain={grain} {...common} />
      </TabPanel>
      <TabPanel id="tou" active={tab}>
        <div className="mb-3 flex flex-wrap gap-3">
          <Field id="tou-entity" label="Report on">
            <Select id="tou-entity" value={entity} onChange={(e) => update({ entity: e.target.value as Entity })}>
              <option value="pbs">PBS</option><option value="grids">Grid</option><option value="zones">Zone</option><option value="feeders">Feeder</option>
            </Select>
          </Field>
          <Field id="tou-grain" label="Breakdown">
            <Select id="tou-grain" value={touGrain} onChange={(e) => update({ touGrain: e.target.value as TouGrain })}>
              <option value="SUMMARY">Whole period</option><option value="DAILY">By day</option><option value="MONTHLY">By month</option>
              <option value="HOUR_OF_DAY">By hour of day (profile)</option>
            </Select>
          </Field>
        </div>
        <TouReport enabled={tab === "tou" && check.ok} entity={entity} grain={touGrain} {...common} />
      </TabPanel>
      <TabPanel id="completeness" active={tab}>
        <Field id="rep-group" label="Group by">
          <Select id="rep-group" value={groupBy} onChange={(e) => update({ groupBy: e.target.value as GroupBy })}>
            <option value="pbs">PBS</option><option value="grid">Grid</option><option value="zone">Zone</option>
          </Select>
        </Field>
        <CompletenessReport enabled={tab === "completeness" && check.ok} groupBy={groupBy} {...common} />
      </TabPanel>
      <TabPanel id="missing" active={tab}><MissingReport enabled={tab === "missing" && check.ok} {...common} /></TabPanel>
      <TabPanel id="quality" active={tab}><QualityReport enabled={tab === "quality" && check.ok} {...common} /></TabPanel>
      {seesLate && <TabPanel id="late" active={tab}><LateReport enabled={tab === "late" && check.ok} {...common} /></TabPanel>}
      {canConfigureEligibility(user) && <Card><EligibilityCard /></Card>}
    </div>
  );
}

interface PanelProps { enabled: boolean; range: { from: string; to: string }; statuses: string[]; place: Place; hours: HourWindow }

function EntityReport({ enabled, entity, grain, range, statuses, place, hours }: PanelProps & { entity: Entity; grain: Grain }) {
  const api = useApi();
  const { limit, offset, setOffset } = usePaging();
  const query = useQuery({
    queryKey: ["report", entity, grain, range, statuses, place, hours, limit, offset], enabled, placeholderData: keepPreviousData,
    queryFn: () => api.reports[entity]({ ...reportQuery({ from: range.from, to: range.to, statuses, grain, place, hours }), limit, offset }),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.total === 0} emptyMessage="No entries with the selected statuses in this period.">
      {(r) => {
        // Columns follow the rows the SERVER returned (meta.grain, meta.filters): while a new grain or hour filter loads, the
        // previous rows stay on screen with their own labels. Inside an hour filter the peak is "Highest in selected hours" (Q1).
        const windowed = rowsHaveHourWindow(r.meta);
        const monthly = forHourWindow(MONTHLY_COLUMNS, windowed);
        const daily = forHourWindow(DAILY_COLUMNS, windowed);
        const period = forHourWindow(PERIOD_COLUMNS, windowed);
        return (
        <div className="space-y-2">
          <MetaNotes meta={r.meta} />
          {r.meta.grain === "HOURLY"
            ? <><DataTable data={r.items as HourlyRow[]} columns={columnsFor(HOURLY_COLUMNS)} caption={`Hourly ${entity} report`} /><ExportButton specs={HOURLY_COLUMNS} rows={r.items as HourlyRow[]} kind={`${entity}-hourly`} from={range.from} to={range.to} /></>
            : r.meta.grain === "PERIOD"
              ? <><DataTable data={r.items as PeriodRow[]} columns={columnsFor(period)} caption={`Whole-period ${entity} report, ${r.meta.date_from} to ${r.meta.date_to}`} /><ExportButton specs={period} rows={r.items as PeriodRow[]} kind={`${entity}-period`} from={range.from} to={range.to} /></>
            : r.meta.grain === "MONTHLY"
              ? <><DataTable data={r.items as MonthlyRow[]} columns={columnsFor(monthly)} caption={`Monthly ${entity} report`} /><ExportButton specs={monthly} rows={r.items as MonthlyRow[]} kind={`${entity}-monthly`} from={range.from} to={range.to} /></>
              : <><DataTable data={r.items as DailyRow[]} columns={columnsFor(daily)} caption={`Daily ${entity} report`} /><ExportButton specs={daily} rows={r.items as DailyRow[]} kind={`${entity}-daily`} from={range.from} to={range.to} /></>}
          <FileExportButtons query={exportQuery("entity", { from: range.from, to: range.to, statuses, grain, place, hours, entity })} name={`bpms-${entity}-${grain.toLowerCase()}-${range.from}-${range.to}`} />
          <PaginationBar total={r.total} limit={r.limit} offset={r.offset} shown={r.items.length} onChange={setOffset} />
        </div>
        );
      }}
    </QueryState>
  );
}

const TOU_GRAIN_LABEL: Record<TouGrain, string> = { SUMMARY: "whole period", DAILY: "daily", MONTHLY: "monthly", HOUR_OF_DAY: "hour-of-day" };

/** Task 8: averages and maxima per TOU category. MW only (no energy); MIXED and UNCLASSIFIED hours are shown, never allocated. */
function TouReport({ enabled, entity, grain, range, statuses, place, hours }: PanelProps & { entity: Entity; grain: TouGrain }) {
  const api = useApi();
  const { limit, offset, setOffset } = usePaging();
  const query = useQuery({
    queryKey: ["report", "tou", entity, grain, range, statuses, place, hours, limit, offset], enabled, placeholderData: keepPreviousData,
    queryFn: () => api.reports.tou({ ...touQuery({ from: range.from, to: range.to, statuses, entity, grain, place, hours }), limit, offset }),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.total === 0} emptyMessage="No entries with the selected statuses in this period.">
      {(r) => {
        const shown = r.meta.grain as TouGrain;   // the grain of these rows (previous rows stay on screen while a new grain loads)
        const specs = forHourWindow(touColumns(shown), rowsHaveHourWindow(r.meta));
        return (
        <div className="space-y-2">
          <TouNotes meta={r.meta} />
          <DataTable data={r.items} columns={columnsFor(specs)} caption={`Time-of-use ${entity} report, ${TOU_GRAIN_LABEL[shown] ?? shown}`} />
          <ExportButton specs={specs} rows={r.items} kind={`${entity}-tou-${shown}`} from={range.from} to={range.to} />
          <FileExportButtons query={exportQuery("tou", { from: range.from, to: range.to, statuses, place, hours, entity, touGrain: grain })} name={`bpms-${entity}-tou-${range.from}-${range.to}`} />
          <PaginationBar total={r.total} limit={r.limit} offset={r.offset} shown={r.items.length} onChange={setOffset} />
        </div>
        );
      }}
    </QueryState>
  );
}

function TouNotes({ meta }: { meta: TouMeta }) {
  const versions = meta.tou_schedule_version_ids;
  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-600">
        Counting entries with status: <strong>{meta.statuses.join(", ")}</strong>. {policyCaption(meta)}{" "}
        Holiday calendar revision {meta.holiday_calendar_revision}{meta.holiday_calendar_is_current ? " (current)" : " (not the current revision)"}.{" "}
        {versions.length === 0 ? "No TOU schedule applied to any entry in this period." : `TOU schedule versions used: ${versions.map((v) => `#${v}`).join(", ")}.`}
      </p>
      <WarningList warnings={meta.warnings} />
    </div>
  );
}

function CompletenessReport({ enabled, groupBy, range, statuses, place, hours }: PanelProps & { groupBy: GroupBy }) {
  const api = useApi();
  const query = useQuery({
    queryKey: ["report", "completeness", groupBy, range, statuses, place, hours], enabled,
    queryFn: () => api.reports.completeness(reportQuery({ from: range.from, to: range.to, statuses, groupBy, place, hours })),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.items.length === 0} emptyMessage="Nothing to evaluate in this period.">
      {(r) => (
        <div className="space-y-2">
          <MetaNotes meta={r.meta} />
          <DataTable data={r.items as CompletenessRow[]} columns={columnsFor(COMPLETENESS_COLUMNS)} caption="Data completeness" />
          <ExportButton specs={COMPLETENESS_COLUMNS} rows={r.items as CompletenessRow[]} kind={`completeness-${groupBy}`} from={range.from} to={range.to} />
          <FileExportButtons query={exportQuery("completeness", { from: range.from, to: range.to, statuses, place, hours, groupBy })} name={`bpms-completeness-${range.from}-${range.to}`} />
        </div>
      )}
    </QueryState>
  );
}

/** HE-1: accounts that can enter values get an Enter link per row, opening Hourly entry on that feeder's missing hours
 *  ("Needs entry"). The rows are already limited to what the account may read; the entry page and the server check again. */
const MISSING_ENTER_COLUMN = col<MissingRow>("Action", (r) => (
  <Link to={enterLinkFor(r)} className="inline-flex min-h-9 items-center rounded bg-blue-700 px-3 text-sm font-semibold text-white hover:bg-blue-800"
    aria-label={`Enter missing values for ${r.pbs_code} ${r.feeder_code} on ${r.entry_date}`}>Enter</Link>
), "enter");

function MissingReport({ enabled, range, statuses, place, hours }: PanelProps) {
  const api = useApi();
  const user = useCurrentUser();
  const columns = can(user, PERM.ENTRIES_WRITE) ? [...columnsFor(MISSING_COLUMNS), MISSING_ENTER_COLUMN] : columnsFor(MISSING_COLUMNS);
  const { limit, offset, setOffset } = usePaging();
  const query = useQuery({
    queryKey: ["report", "missing", range, statuses, place, hours, limit, offset], enabled, placeholderData: keepPreviousData,
    queryFn: () => api.reports.missing({ ...reportQuery({ from: range.from, to: range.to, statuses, place, hours }), limit, offset }),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.total === 0} emptyMessage="No missing hours found in this period.">
      {(r) => (
        <div className="space-y-2">
          <MetaNotes meta={r.meta} />
          <DataTable data={r.items as MissingRow[]} columns={columns} caption="Feeder-days with missing hours" />
          <ExportButton specs={MISSING_COLUMNS} rows={r.items as MissingRow[]} kind="missing-data" from={range.from} to={range.to} />
          <FileExportButtons query={exportQuery("missing", { from: range.from, to: range.to, statuses, place, hours })} name={`bpms-missing-data-${range.from}-${range.to}`} />
          <PaginationBar total={r.total} limit={r.limit} offset={r.offset} shown={r.items.length} onChange={setOffset} />
        </div>
      )}
    </QueryState>
  );
}

function LateReport({ enabled, range, statuses, place, hours }: PanelProps) {
  const api = useApi();
  const { limit, offset, setOffset } = usePaging();
  const query = useQuery({
    queryKey: ["report", "late", range, statuses, place, hours, limit, offset], enabled, placeholderData: keepPreviousData,
    queryFn: () => api.reports.late({ ...reportQuery({ from: range.from, to: range.to, statuses, place, hours }), limit, offset }),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.total === 0} emptyMessage="No entries in this period.">
      {(r) => (
        <div className="space-y-2">
          <p className="text-xs text-slate-600">
            Counting entries with status: <strong>{r.meta.statuses.join(", ")}</strong>. A late share leaves out entries recorded
            before lateness was tracked; it is blank when none were judged.
          </p>
          <WarningList warnings={r.meta.warnings} />
          <DataTable data={r.items as LateRow[]} columns={columnsFor(LATE_COLUMNS)} caption="Late entries by PBS and day" />
          <ExportButton specs={LATE_COLUMNS} rows={r.items as LateRow[]} kind="late-entries" from={range.from} to={range.to} />
          <FileExportButtons query={exportQuery("late", { from: range.from, to: range.to, statuses, place, hours })} name={`bpms-late-entries-${range.from}-${range.to}`} />
          <PaginationBar total={r.total} limit={r.limit} offset={r.offset} shown={r.items.length} onChange={setOffset} />
        </div>
      )}
    </QueryState>
  );
}

function QualityReport({ enabled, range, statuses, place, hours }: PanelProps) {
  const api = useApi();
  const query = useQuery({
    queryKey: ["report", "quality", range, statuses, place, hours], enabled,
    queryFn: () => api.reports.dataQuality(reportQuery({ from: range.from, to: range.to, statuses, place, hours })),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.items.length === 0} emptyMessage="No PBS to evaluate in this period.">
      {(r) => (
        <div className="space-y-2">
          <MetaNotes meta={r.meta} />
          <DataTable data={r.items as DataQualityRow[]} columns={columnsFor(QUALITY_COLUMNS)} caption="Data quality by PBS" />
          <ExportButton specs={QUALITY_COLUMNS} rows={r.items as DataQualityRow[]} kind="data-quality" from={range.from} to={range.to} />
          <FileExportButtons query={exportQuery("quality", { from: range.from, to: range.to, statuses, place, hours })} name={`bpms-data-quality-${range.from}-${range.to}`} />
        </div>
      )}
    </QueryState>
  );
}
