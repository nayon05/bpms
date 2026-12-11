import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import type { GridForecast } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Skeleton } from "../../components/feedback/Skeleton";
import { Field } from "../../components/forms/Field";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Card } from "../../components/ui/Card";
import { Input, Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { horizonOptions } from "../../lib/dashboard";
import { todayInTz } from "../../lib/dates";
import { formatDate, formatDateTime } from "../../lib/format";
import { parseGridForecastParams, withGridParam, type GridParamKey } from "../../lib/gridForecast";
import { AggregateHourTable, ExcludedNotice, HoursSummaryCard } from "./AggregateHours";

export function GridForecastPage() {
  const api = useApi();
  const allPbs = useCurrentUser()?.scope === "ALL";
  const [params, setParams] = useSearchParams();
  const state = parseGridForecastParams(params);
  const set = (key: GridParamKey, v: string | number | null) => setParams(withGridParam(params, key, v), { replace: true });

  const grids = useQuery({ queryKey: ["forecast-grids"], queryFn: () => api.forecasting.grids({ limit: 200 }), enabled: allPbs });
  const targets = useQuery({ queryKey: ["targets", "grid-forecast"], queryFn: () => api.forecasting.targets.list({ limit: 200 }), enabled: allPbs });
  const gridId = state.gridId ?? grids.data?.items[0]?.id ?? null;
  const targetList = targets.data?.items ?? [];
  const targetId = state.targetId ?? (targetList.find((t) => t.status === "APPROVED") ?? targetList[0])?.id ?? null;
  const date = state.date ?? todayInTz();
  const ready = allPbs && gridId !== null && targetId !== null;
  const forecast = useQuery({
    queryKey: ["grid-forecast", gridId, targetId, date, state.horizon],
    queryFn: () => api.forecasting.gridForecast(gridId as number, { forecast_date: date, target_definition_id: targetId as number, horizon: state.horizon }),
    enabled: ready,
    refetchInterval: 60_000,
  });

  if (!allPbs) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold">Grid forecast</h1>
        <Alert kind="info">
          Grid forecasts are available only to accounts that can see every PBS: a Grid's feeders can serve several PBS, so a
          Grid total would include PBS outside your access.
        </Alert>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-4">
        <h1 className="mr-auto text-xl font-semibold">Grid forecast</h1>
        <div className="w-56">
          <Field id="grid" label="Grid">
            <Select id="grid" value={gridId ?? ""} onChange={(e) => set("grid", e.target.value || null)} disabled={!grids.data?.items.length}>
              {grids.data?.items.map((g) => <option key={g.id} value={g.id}>{g.code} · {g.name}{g.is_active ? "" : " (inactive)"}</option>)}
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

      {grids.isError && <Alert kind="error" title="Grids could not be loaded">{(grids.error as Error).message}</Alert>}
      {targets.isError && <Alert kind="error" title="Target definitions could not be loaded">{(targets.error as Error).message}</Alert>}
      {grids.isSuccess && grids.data.items.length === 0 && <Alert kind="info">No Grid exists yet.</Alert>}
      {targets.isSuccess && targetList.length === 0 && <Alert kind="info">No forecasting target definition exists yet, so there is no forecast to show.</Alert>}

      {ready && (
        <QueryState query={forecast} loading={<Skeleton blocks={2} height="h-28" />}>
          {(f) => <HourlyView forecast={f} />}
        </QueryState>
      )}
    </div>
  );
}

function HourlyView({ forecast: f }: { forecast: GridForecast }) {
  const { partial_hours, missing_hours } = f.summary;
  const nothing = missing_hours === f.hours.length;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-3">
        <Card title="Grid">
          <div className="space-y-1 text-sm">
            <div>{f.grid_code} · {f.grid_name}{f.grid_is_active ? "" : " (inactive)"}</div>
            <div>{formatDate(f.forecast_date)} · {f.horizon_hours} h ahead · hourly only</div>
            <div>Target: {f.target.name} v{f.target.version} <Badge tone={statusTone(f.target.status)}>{f.target.status}</Badge></div>
          </div>
        </Card>
        <HoursSummaryCard summary={f.summary} />
        <Card title="Feeders of this Grid">
          {f.feeders.length === 0 ? (
            <p className="text-sm">This Grid has no feeders.</p>
          ) : (
            <p className="text-sm">{f.feeders.map((x) => `${x.code}${x.is_active ? "" : " (inactive)"}`).join(", ")}</p>
          )}
          <p className="mt-2 text-xs text-slate-600">
            A feeder counts in an hour only while it is assigned to a PBS; an inactive feeder only when it has a forecast.
          </p>
          <p className="mt-2 text-xs text-slate-600">Newest forecast used: {formatDateTime(f.generated_at)}</p>
        </Card>
      </div>
      <Alert kind="info">A Grid and a PBS are two views of the same feeders: never add Grid totals to PBS totals.</Alert>
      {f.target.status !== "APPROVED" && (
        <Alert kind="warning">The target definition is {f.target.status}: these values are not official demand forecasts.</Alert>
      )}
      {partial_hours > 0 && (
        <Alert kind="warning" title="Some hours are partial">
          A partial value is the sum of the feeders that have a forecast for that hour only. It is not a Grid total: the missing feeders are listed for each hour.
        </Alert>
      )}
      {nothing && (
        <Alert kind="info">
          {f.feeders.length === 0
            ? "This Grid has no feeders, so there is no Grid forecast."
            : "No feeder of this Grid has a forecast for this date, target and lead time. Missing forecasts are never shown as zero. Feeder forecasts come from per-feeder models (Training runs, Forecast for: a feeder)."}
        </Alert>
      )}
      <Card title="Hourly Grid forecast">
        <AggregateHourTable hours={f.hours} level="Grid" breakdownLabel={null} caption={`Hourly Grid forecast for ${f.grid_code} on ${f.forecast_date}`} />
      </Card>
      <ExcludedNotice hours={f.hours} />
      <ul className="list-disc pl-5 text-xs text-slate-600">{f.notes.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}
