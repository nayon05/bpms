// BREB forecast (decision GF-12): the hourly sum of all PBS forecasts, i.e. every feeder forecast counted once under the PBS it was
// assigned to in that hour, with each Zone's own status. Only accounts that can see every PBS may read it; the server enforces
// that (404 otherwise), and this screen does not ask the server for anything on behalf of another account.
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import type { BrebForecast } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Skeleton } from "../../components/feedback/Skeleton";
import { Field } from "../../components/forms/Field";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Card } from "../../components/ui/Card";
import { Input, Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { parseBrebForecastParams, withBrebParam, type BrebParamKey } from "../../lib/brebForecast";
import { horizonOptions } from "../../lib/dashboard";
import { todayInTz } from "../../lib/dates";
import { formatDate, formatDateTime } from "../../lib/format";
import { AggregateHourTable, ExcludedNotice, HoursSummaryCard } from "./AggregateHours";

export function BrebForecastPage() {
  const api = useApi();
  const allPbs = useCurrentUser()?.scope === "ALL";
  const [params, setParams] = useSearchParams();
  const state = parseBrebForecastParams(params);
  const set = (key: BrebParamKey, v: string | number | null) => setParams(withBrebParam(params, key, v), { replace: true });

  const targets = useQuery({ queryKey: ["targets", "breb-forecast"], queryFn: () => api.forecasting.targets.list({ limit: 200 }), enabled: allPbs });
  const targetList = targets.data?.items ?? [];
  const targetId = state.targetId ?? (targetList.find((t) => t.status === "APPROVED") ?? targetList[0])?.id ?? null;
  const date = state.date ?? todayInTz();
  const ready = allPbs && targetId !== null;
  const forecast = useQuery({
    queryKey: ["breb-forecast", targetId, date, state.horizon],
    queryFn: () => api.forecasting.breb({ forecast_date: date, target_definition_id: targetId as number, horizon: state.horizon }),
    enabled: ready,
    refetchInterval: 60_000,
  });

  if (!allPbs) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold">BREB forecast</h1>
        <Alert kind="info">
          The BREB forecast is available only to accounts that can see every PBS: it is the total of all PBS. Use the Zone forecast
          for the Zones you can read.
        </Alert>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-4">
        <h1 className="mr-auto text-xl font-semibold">BREB forecast</h1>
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

      {targets.isError && <Alert kind="error" title="Target definitions could not be loaded">{(targets.error as Error).message}</Alert>}
      {targets.isSuccess && targetList.length === 0 && <Alert kind="info">No forecasting target definition exists yet, so there is no forecast to show.</Alert>}

      {ready && (
        <QueryState query={forecast} loading={<Skeleton blocks={2} height="h-28" />}>
          {(f) => <HourlyView forecast={f} />}
        </QueryState>
      )}
    </div>
  );
}

function HourlyView({ forecast: f }: { forecast: BrebForecast }) {
  const { partial_hours, missing_hours } = f.summary;
  const nothing = missing_hours === f.hours.length;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-3">
        <Card title="BREB">
          <div className="space-y-1 text-sm">
            <div>All PBS · {f.zones.length} Zone(s)</div>
            <div>{formatDate(f.forecast_date)} · {f.horizon_hours} h ahead · hourly only</div>
            <div>Target: {f.target.name} v{f.target.version} <Badge tone={statusTone(f.target.status)}>{f.target.status}</Badge></div>
          </div>
        </Card>
        <HoursSummaryCard summary={f.summary} />
        <Card title="How it is computed">
          <p className="text-sm">The sum of all PBS forecasts: every feeder forecast is counted once, under the PBS it was assigned to in that hour.</p>
          <p className="mt-2 text-xs text-slate-600">Newest forecast used: {formatDateTime(f.generated_at)}</p>
        </Card>
      </div>
      {f.target.status !== "APPROVED" && (
        <Alert kind="warning">The target definition is {f.target.status}: these values are not official demand forecasts.</Alert>
      )}
      {partial_hours > 0 && (
        <Alert kind="warning" title="Some hours are partial">
          A partial value is the sum of the feeders that have a forecast for that hour only. It is not a BREB total: the missing feeders and their PBS are listed for each hour.
        </Alert>
      )}
      {nothing && (
        <Alert kind="info">No feeder has a forecast for this date, target and lead time. Missing forecasts are never shown as zero.</Alert>
      )}
      <Card title="Hourly BREB forecast">
        <AggregateHourTable hours={f.hours} level="BREB" breakdownLabel="Zones (own status)" caption={`Hourly BREB forecast on ${f.forecast_date}`} />
      </Card>
      <ExcludedNotice hours={f.hours} />
      <ul className="list-disc pl-5 text-xs text-slate-600">{f.notes.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}
