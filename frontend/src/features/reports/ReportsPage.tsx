import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import type { CompletenessRow, DailyRow, DataQualityRow, HourlyRow, MissingRow, MonthlyRow, TouMeta } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { DateRangeFields } from "../../components/forms/DateRangeFields";
import { Field } from "../../components/forms/Field";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Alert } from "../../components/feedback/Alert";
import { Card } from "../../components/ui/Card";
import { Select } from "../../components/ui/Input";
import { TabPanel, Tabs } from "../../components/ui/Tabs";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { usePaging } from "../../hooks/usePaging";
import { addDays, checkRange, todayInTz } from "../../lib/dates";
import {
  COMPLETENESS_COLUMNS, DAILY_COLUMNS, HOURLY_COLUMNS, maxDaysFor, MISSING_COLUMNS, MONTHLY_COLUMNS, QUALITY_COLUMNS, reportQuery, touColumns, touQuery,
  type Entity, type Grain, type TouGrain,
} from "../../lib/reports";
import { WarningList } from "../../components/feedback/Alert";
import { policyCaption } from "../../lib/eligibility";
import { canConfigureEligibility } from "../../lib/eligibility";
import { EligibilityCard } from "./EligibilityCard";
import { StatusChecks } from "./StatusChecks";
import { col } from "../../components/tables/DataTable";
import { enterLinkFor } from "../../lib/entryRows";
import { can, PERM } from "../../lib/permissions";
import { columnsFor, DataTable, ExportButton, FileExportButtons, MetaNotes } from "./ReportTable";

const TABS = [
  { id: "entity", label: "PBS / Grid / Zone" }, { id: "tou", label: "Time of use" }, { id: "completeness", label: "Completeness" },
  { id: "missing", label: "Missing data" }, { id: "quality", label: "Data quality" },
] as const;
type TabId = (typeof TABS)[number]["id"];

export function ReportsPage() {
  const [tab, setTab] = useState<TabId>("entity");
  const [range, setRange] = useState({ from: addDays(todayInTz(), -6), to: todayInTz() });
  const [statuses, setStatuses] = useState<string[]>([]);
  const [entity, setEntity] = useState<Entity>("pbs");
  const [grain, setGrain] = useState<Grain>("DAILY");
  const [touGrain, setTouGrain] = useState<TouGrain>("SUMMARY");
  const [groupBy, setGroupBy] = useState<"pbs" | "grid" | "zone">("pbs");
  const { setOffset } = usePaging();
  const user = useCurrentUser();

  const kind: Grain | "SUMMARY" | "TOU" = tab === "entity" ? grain : tab === "tou" ? "TOU" : "SUMMARY";
  const limit = maxDaysFor(kind);
  const check = checkRange(range.from, range.to, limit);
  const reset = () => setOffset(0);

  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Reports</h1>
      <Card>
        <div className="flex flex-wrap items-end gap-4">
          <DateRangeFields idPrefix="rep" from={range.from} to={range.to} maxDays={limit} onChange={(r) => { setRange(r); reset(); }} />
          <StatusChecks value={statuses} onChange={(v) => { setStatuses(v); reset(); }} />
        </div>
      </Card>
      <Tabs tabs={TABS} active={tab} onChange={(id) => { setTab(id as TabId); reset(); }} label="Report type" />
      {!check.ok && <Alert kind="warning">{check.error}</Alert>}

      <TabPanel id="entity" active={tab}>
        <div className="mb-3 flex flex-wrap gap-3">
          <Field id="rep-entity" label="Report on">
            <Select id="rep-entity" value={entity} onChange={(e) => { setEntity(e.target.value as Entity); reset(); }}>
              <option value="pbs">PBS</option><option value="grids">Grid</option><option value="zones">Zone</option>
            </Select>
          </Field>
          <Field id="rep-grain" label="Detail">
            <Select id="rep-grain" value={grain} onChange={(e) => { setGrain(e.target.value as Grain); reset(); }}>
              <option value="DAILY">Daily (average, maximum, peak demand)</option><option value="MONTHLY">Monthly</option><option value="HOURLY">Hourly</option>
            </Select>
          </Field>
        </div>
        <EntityReport enabled={tab === "entity" && check.ok} entity={entity} grain={grain} range={range} statuses={statuses} />
      </TabPanel>
      <TabPanel id="tou" active={tab}>
        <div className="mb-3 flex flex-wrap gap-3">
          <Field id="tou-entity" label="Report on">
            <Select id="tou-entity" value={entity} onChange={(e) => { setEntity(e.target.value as Entity); reset(); }}>
              <option value="pbs">PBS</option><option value="grids">Grid</option><option value="zones">Zone</option>
            </Select>
          </Field>
          <Field id="tou-grain" label="Breakdown">
            <Select id="tou-grain" value={touGrain} onChange={(e) => { setTouGrain(e.target.value as TouGrain); reset(); }}>
              <option value="SUMMARY">Whole period</option><option value="DAILY">By day</option><option value="MONTHLY">By month</option>
              <option value="HOUR_OF_DAY">By hour of day (profile)</option>
            </Select>
          </Field>
        </div>
        <TouReport enabled={tab === "tou" && check.ok} entity={entity} grain={touGrain} range={range} statuses={statuses} />
      </TabPanel>
      <TabPanel id="completeness" active={tab}>
        <Field id="rep-group" label="Group by">
          <Select id="rep-group" value={groupBy} onChange={(e) => setGroupBy(e.target.value as "pbs" | "grid" | "zone")}>
            <option value="pbs">PBS</option><option value="grid">Grid</option><option value="zone">Zone</option>
          </Select>
        </Field>
        <CompletenessReport enabled={tab === "completeness" && check.ok} groupBy={groupBy} range={range} statuses={statuses} />
      </TabPanel>
      <TabPanel id="missing" active={tab}><MissingReport enabled={tab === "missing" && check.ok} range={range} statuses={statuses} /></TabPanel>
      <TabPanel id="quality" active={tab}><QualityReport enabled={tab === "quality" && check.ok} range={range} statuses={statuses} /></TabPanel>
      {canConfigureEligibility(user) && <Card><EligibilityCard /></Card>}
    </div>
  );
}

interface PanelProps { enabled: boolean; range: { from: string; to: string }; statuses: string[] }

function EntityReport({ enabled, entity, grain, range, statuses }: PanelProps & { entity: Entity; grain: Grain }) {
  const api = useApi();
  const { limit, offset, setOffset } = usePaging();
  const query = useQuery({
    queryKey: ["report", entity, grain, range, statuses, limit, offset], enabled, placeholderData: keepPreviousData,
    queryFn: () => api.reports[entity]({ ...reportQuery({ from: range.from, to: range.to, statuses, grain }), limit, offset }),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.total === 0} emptyMessage="No entries with the selected statuses in this period.">
      {(r) => (
        <div className="space-y-2">
          <MetaNotes meta={r.meta} />
          {/* Columns follow the grain of the rows the SERVER returned (meta.grain): while a new grain loads, the previous rows stay on screen. */}
          {r.meta.grain === "HOURLY"
            ? <><DataTable data={r.items as HourlyRow[]} columns={columnsFor(HOURLY_COLUMNS)} caption={`Hourly ${entity} report`} /><ExportButton specs={HOURLY_COLUMNS} rows={r.items as HourlyRow[]} kind={`${entity}-hourly`} from={range.from} to={range.to} /></>
            : r.meta.grain === "MONTHLY"
              ? <><DataTable data={r.items as MonthlyRow[]} columns={columnsFor(MONTHLY_COLUMNS)} caption={`Monthly ${entity} report`} /><ExportButton specs={MONTHLY_COLUMNS} rows={r.items as MonthlyRow[]} kind={`${entity}-monthly`} from={range.from} to={range.to} /></>
              : <><DataTable data={r.items as DailyRow[]} columns={columnsFor(DAILY_COLUMNS)} caption={`Daily ${entity} report`} /><ExportButton specs={DAILY_COLUMNS} rows={r.items as DailyRow[]} kind={`${entity}-daily`} from={range.from} to={range.to} /></>}
          <FileExportButtons entity={entity} grain={grain} from={range.from} to={range.to} statuses={statuses} />
          <PaginationBar total={r.total} limit={r.limit} offset={r.offset} shown={r.items.length} onChange={setOffset} />
        </div>
      )}
    </QueryState>
  );
}

const TOU_GRAIN_LABEL: Record<TouGrain, string> = { SUMMARY: "whole period", DAILY: "daily", MONTHLY: "monthly", HOUR_OF_DAY: "hour-of-day" };

/** Task 8: averages and maxima per TOU category. MW only (no energy); MIXED and UNCLASSIFIED hours are shown, never allocated. */
function TouReport({ enabled, entity, grain, range, statuses }: PanelProps & { entity: Entity; grain: TouGrain }) {
  const api = useApi();
  const { limit, offset, setOffset } = usePaging();
  const query = useQuery({
    queryKey: ["report", "tou", entity, grain, range, statuses, limit, offset], enabled, placeholderData: keepPreviousData,
    queryFn: () => api.reports.tou({ ...touQuery({ from: range.from, to: range.to, statuses, entity, grain }), limit, offset }),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.total === 0} emptyMessage="No entries with the selected statuses in this period.">
      {(r) => {
        const shown = r.meta.grain as TouGrain;   // the grain of these rows (previous rows stay on screen while a new grain loads)
        const specs = touColumns(shown);
        return (
        <div className="space-y-2">
          <TouNotes meta={r.meta} />
          <DataTable data={r.items} columns={columnsFor(specs)} caption={`Time-of-use ${entity} report, ${TOU_GRAIN_LABEL[shown] ?? shown}`} />
          <ExportButton specs={specs} rows={r.items} kind={`${entity}-tou-${shown}`} from={range.from} to={range.to} />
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

function CompletenessReport({ enabled, groupBy, range, statuses }: PanelProps & { groupBy: "pbs" | "grid" | "zone" }) {
  const api = useApi();
  const query = useQuery({ queryKey: ["report", "completeness", groupBy, range, statuses], enabled, queryFn: () => api.reports.completeness(reportQuery({ from: range.from, to: range.to, statuses, groupBy })) });
  return (
    <QueryState query={query} isEmpty={(r) => r.items.length === 0} emptyMessage="Nothing to evaluate in this period.">
      {(r) => (
        <div className="space-y-2">
          <MetaNotes meta={r.meta} />
          <DataTable data={r.items as CompletenessRow[]} columns={columnsFor(COMPLETENESS_COLUMNS)} caption="Data completeness" />
          <ExportButton specs={COMPLETENESS_COLUMNS} rows={r.items as CompletenessRow[]} kind={`completeness-${groupBy}`} from={range.from} to={range.to} />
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

function MissingReport({ enabled, range, statuses }: PanelProps) {
  const api = useApi();
  const user = useCurrentUser();
  const columns = can(user, PERM.ENTRIES_WRITE) ? [...columnsFor(MISSING_COLUMNS), MISSING_ENTER_COLUMN] : columnsFor(MISSING_COLUMNS);
  const { limit, offset, setOffset } = usePaging();
  const query = useQuery({
    queryKey: ["report", "missing", range, statuses, limit, offset], enabled, placeholderData: keepPreviousData,
    queryFn: () => api.reports.missing({ ...reportQuery({ from: range.from, to: range.to, statuses }), limit, offset }),
  });
  return (
    <QueryState query={query} isEmpty={(r) => r.total === 0} emptyMessage="No missing hours found in this period.">
      {(r) => (
        <div className="space-y-2">
          <MetaNotes meta={r.meta} />
          <DataTable data={r.items as MissingRow[]} columns={columns} caption="Feeder-days with missing hours" />
          <ExportButton specs={MISSING_COLUMNS} rows={r.items as MissingRow[]} kind="missing-data" from={range.from} to={range.to} />
          <PaginationBar total={r.total} limit={r.limit} offset={r.offset} shown={r.items.length} onChange={setOffset} />
        </div>
      )}
    </QueryState>
  );
}

function QualityReport({ enabled, range, statuses }: PanelProps) {
  const api = useApi();
  const query = useQuery({ queryKey: ["report", "quality", range, statuses], enabled, queryFn: () => api.reports.dataQuality(reportQuery({ from: range.from, to: range.to, statuses })) });
  return (
    <QueryState query={query} isEmpty={(r) => r.items.length === 0} emptyMessage="No PBS to evaluate in this period.">
      {(r) => (
        <div className="space-y-2">
          <MetaNotes meta={r.meta} />
          <DataTable data={r.items as DataQualityRow[]} columns={columnsFor(QUALITY_COLUMNS)} caption="Data quality by PBS" />
          <ExportButton specs={QUALITY_COLUMNS} rows={r.items as DataQualityRow[]} kind="data-quality" from={range.from} to={range.to} />
        </div>
      )}
    </QueryState>
  );
}
