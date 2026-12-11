import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import type { ZoneForecast } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Skeleton } from "../../components/feedback/Skeleton";
import { Field } from "../../components/forms/Field";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Card } from "../../components/ui/Card";
import { Input, Select } from "../../components/ui/Input";
import { TabPanel, Tabs } from "../../components/ui/Tabs";
import { useApi } from "../../hooks/useApi";
import { horizonOptions } from "../../lib/dashboard";
import { todayInTz } from "../../lib/dates";
import { formatDate, formatDateTime } from "../../lib/format";
import { parseZoneForecastParams, withParam } from "../../lib/zoneForecast";
import { AggregateHourTable, ExcludedNotice, HoursSummaryCard } from "./AggregateHours";

const VIEWS = [{ id: "hourly", label: "Hourly" }, { id: "daily", label: "Daily" }] as const;

const VIEWS_NOTE = "Zone forecast = sum of its PBS forecasts; each PBS forecast = sum of the feeders assigned to it in that hour.";

export function ZoneForecastPage() {
  const api = useApi();
  const [params, setParams] = useSearchParams();
  const state = parseZoneForecastParams(params);
  const set = (key: "zone" | "target" | "date" | "horizon" | "view", v: string | number | null) =>
    setParams(withParam(params, key, v), { replace: true });

  const zones = useQuery({ queryKey: ["forecast-zones"], queryFn: () => api.forecasting.zones({ limit: 200 }) });
  const targets = useQuery({ queryKey: ["targets", "zone-forecast"], queryFn: () => api.forecasting.targets.list({ limit: 200 }) });
  const zoneId = state.zoneId ?? zones.data?.items[0]?.id ?? null;
  const targetList = targets.data?.items ?? [];
  const targetId = state.targetId ?? (targetList.find((t) => t.status === "APPROVED") ?? targetList[0])?.id ?? null;
  const date = state.date ?? todayInTz();
  const ready = zoneId !== null && targetId !== null;
  const forecast = useQuery({
    queryKey: ["zone-forecast", zoneId, targetId, date, state.horizon],
    queryFn: () => api.forecasting.zoneForecast(zoneId as number, { forecast_date: date, target_definition_id: targetId as number, horizon: state.horizon }),
    enabled: ready,
    refetchInterval: 60_000,
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-4">
        <h1 className="mr-auto text-xl font-semibold">Zone forecast</h1>
        <div className="w-56">
          <Field id="zone" label="Zone">
            <Select id="zone" value={zoneId ?? ""} onChange={(e) => set("zone", e.target.value || null)} disabled={!zones.data?.items.length}>
              {zones.data?.items.map((z) => <option key={z.id} value={z.id}>{z.code} · {z.name}</option>)}
            </Select>
          </Field>
        </div>
        <div className="w-56">
          <Field id="target" label="Target definition">
            <Select id="target" value={targetId ?? ""} onChange={(e) => set("target", e.target.value || null)} disabled={!targetList.length}>
              {targetList.map((t) => <option key={t.id} value={t.id}>{t.name} v{t.version} ({t.status})</option>)}
            </Select>
          </Field>
        </div>
        <div className="w-44">
          <Field id="date" label="Forecast date">
            <Input id="date" type="date" value={date} onChange={(e) => set("date", e.target.value || null)} />
          </Field>
        </div>
        <div className="w-40">
          <Field id="horizon" label="Lead time">
            <Select id="horizon" value={state.horizon} onChange={(e) => set("horizon", Number(e.target.value))}>
              {horizonOptions().map((h) => <option key={h} value={h}>{h} h ahead</option>)}
            </Select>
          </Field>
        </div>
      </div>

      {zones.isError && <Alert kind="error" title="Zones could not be loaded">{(zones.error as Error).message}</Alert>}
      {targets.isError && <Alert kind="error" title="Target definitions could not be loaded">{(targets.error as Error).message}</Alert>}
      {zones.isSuccess && zones.data.items.length === 0 && (
        <Alert kind="info">No Zone is available to you. A Zone forecast is shown only for Zones all of whose PBS you may read.</Alert>
      )}
      {targets.isSuccess && targetList.length === 0 && <Alert kind="info">No forecasting target definition exists yet, so there is no forecast to show.</Alert>}

      <Tabs tabs={VIEWS} active={state.view} onChange={(v) => set("view", v === "hourly" ? null : v)} label="Zone forecast view" />
      <TabPanel id="hourly" active={state.view}>
        {ready && (
          <QueryState query={forecast} loading={<Skeleton blocks={2} height="h-28" />}>
            {(f) => <HourlyView forecast={f} />}
          </QueryState>
        )}
      </TabPanel>
      <TabPanel id="daily" active={state.view}>
        {ready && (
          <QueryState query={forecast} loading={<Skeleton blocks={1} height="h-20" />}>
            {(f) => <Alert kind="info" title="Daily Zone forecast is not available">{f.daily.reason}</Alert>}
          </QueryState>
        )}
      </TabPanel>
    </div>
  );
}

function HourlyView({ forecast: f }: { forecast: ZoneForecast }) {
  const { partial_hours, missing_hours } = f.summary;
  const nothing = missing_hours === f.hours.length;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-3">
        <Card title="Zone">
          <dl className="space-y-1 text-sm">
            <div>{f.zone_code} · {f.zone_name}</div>
            <div>{formatDate(f.forecast_date)} · {f.horizon_hours} h ahead</div>
            <div>Target: {f.target.name} v{f.target.version} <Badge tone={statusTone(f.target.status)}>{f.target.status}</Badge></div>
          </dl>
        </Card>
        <HoursSummaryCard summary={f.summary} />
        <Card title="PBS in this Zone">
          <p className="text-sm">{f.pbs.length === 0 ? "This Zone has no PBS." : f.pbs.map((p) => `${p.code}${p.is_active ? "" : " (inactive)"}`).join(", ")}</p>
          <p className="mt-2 text-xs text-slate-600">Newest forecast used: {formatDateTime(f.generated_at)}</p>
        </Card>
      </div>
      {f.target.status !== "APPROVED" && (
        <Alert kind="warning">The target definition is {f.target.status}: these values are not official demand forecasts.</Alert>
      )}
      {partial_hours > 0 && (
        <Alert kind="warning" title="Some hours are partial">
          A partial value is the sum of the feeders that have a forecast for that hour only. It is not a Zone total: the missing feeders and their PBS are listed for each hour.
        </Alert>
      )}
      {nothing && (
        <Alert kind="info">
          {f.pbs.length === 0
            ? "This Zone has no PBS, so there is no Zone forecast."
            : "No feeder of this Zone's PBS has a forecast for this date, target and lead time. Missing forecasts are never shown as zero."}
        </Alert>
      )}
      <Card title="Hourly Zone forecast">
        <p className="mb-2 text-xs text-slate-600">{VIEWS_NOTE}</p>
        <AggregateHourTable hours={f.hours} level="Zone" breakdownLabel="PBS (own status)" caption={`Hourly Zone forecast for ${f.zone_code} on ${f.forecast_date}`} />
      </Card>
      <ExcludedNotice hours={f.hours} />
      <ul className="list-disc pl-5 text-xs text-slate-600">{f.notes.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}
