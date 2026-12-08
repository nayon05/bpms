import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/http";
import type { ActualPoint, ForecastOverview, ForecastPoint, PbsForecast } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Alert } from "../../components/feedback/Alert";
import { Skeleton } from "../../components/feedback/Skeleton";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Card } from "../../components/ui/Card";
import { Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { PbsSelect, usePbsList } from "../../hooks/usePbs";
import { formatDateTime, formatMw, relativeAge } from "../../lib/format";
import { can, PERM } from "../../lib/permissions";
import { chartSummary, horizonOptions, modelEvaluationLink, parseDashboardParams, qualityExplanation, withHorizon, withPbs } from "../../lib/dashboard";
import { forecastFreshness, intervalLabel, intervalLegend, mergeActualsAndForecast, windowAroundOrigin } from "../../lib/series";
import { AccuracyPanel } from "./AccuracyPanel";
import { ForecastChart } from "./ForecastChart";

const pointColumns = [
  col<ForecastPoint>("Horizon", (p) => `${p.horizon_hours} h`),
  col<ForecastPoint>("Target time", (p) => formatDateTime(p.target_ts)),
  col<ForecastPoint>("Forecast (MW)", (p) => formatMw(p.predicted_mw, 2)),
  col<ForecastPoint>("Interval (MW)", (p) => intervalLabel(p)),
  col<ForecastPoint>("Data quality", (p) => <Badge tone={statusTone(p.data_quality_status)}>{p.data_quality_status}</Badge>),
];

const actualColumns = [
  col<ActualPoint>("Hour starting", (p) => formatDateTime(p.ts)),
  col<ActualPoint>("Actual (MW)", (p) => formatMw(p.value_mw, 2)),
  col<ActualPoint>("Status", (p) => p.status),
  col<ActualPoint>("Feeders reporting", (p) => `${p.feeders_reporting} of ${p.feeders_expected}`),
];

/** One optional section of the overview. null means the server did not produce it: either it reported why (errors[name], shown
 *  as that section's error) or the section does not apply to this PBS (no active model / no forecast yet; those states are
 *  rendered from `forecast` and never display this section). */
function sectionOrError<K extends "actuals" | "accuracy">(o: ForecastOverview, key: K): NonNullable<ForecastOverview[K]> {
  const value = o[key];
  if (value !== null) return value as NonNullable<ForecastOverview[K]>;
  throw new ApiError(o.errors[key] ? 422 : 404, o.errors[key] ? "section_error" : "not_applicable", o.errors[key] ?? `No ${key} for this PBS yet.`);
}

export function ForecastDashboardPage() {
  const api = useApi();
  const user = useCurrentUser();
  const pbsList = usePbsList();
  // PBS and horizon live in the URL so a view can be bookmarked or shared; invalid values are ignored.
  const [params, setParams] = useSearchParams();
  const { pbsId: pbsFromUrl, horizon } = parseDashboardParams(params);
  const pbsId = pbsFromUrl ?? pbsList.data?.items[0]?.id ?? null;
  const setPbs = (id: number | null) => setParams(withPbs(params, id), { replace: true });
  const setHorizon = (h: "all" | number) => setParams(withHorizon(params, h), { replace: true });
  // G2: ONE request feeds the whole page. Three observers share the same query key and each selects its own part, so the
  // existing per-section loading/error/stale handling keeps working. A section the server could not produce becomes
  // that section's error (never a silent blank); the forecast itself is always present.
  const overviewQuery = {
    queryKey: ["overview", pbsId],
    queryFn: () => api.forecasting.overview(pbsId as number),
    enabled: pbsId !== null,
    refetchInterval: 60_000,
  };
  const forecast = useQuery({ ...overviewQuery, select: (o: ForecastOverview) => o.forecast });
  const actuals = useQuery({ ...overviewQuery, select: (o: ForecastOverview) => sectionOrError(o, "actuals") });
  const accuracy = useQuery({ ...overviewQuery, select: (o: ForecastOverview) => sectionOrError(o, "accuracy") });

  const shownPoints = useMemo(
    () => (forecast.data?.points ?? []).filter((p) => horizon === "all" || p.horizon_hours === horizon),
    [forecast.data, horizon],
  );
  const chartPoints = useMemo(
    () => windowAroundOrigin(mergeActualsAndForecast(actuals.data?.points ?? [], shownPoints), forecast.data?.forecast_origin ?? null, 48),
    [actuals.data, shownPoints, forecast.data],
  );
  const originMs = forecast.data?.forecast_origin ? Date.parse(forecast.data.forecast_origin) : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-4">
        <h1 className="mr-auto text-xl font-semibold">Forecast dashboard</h1>
        <div className="w-64"><Field id="pbs" label="PBS"><PbsSelect id="pbs" value={pbsId} onChange={setPbs} /></Field></div>
        <div className="w-40">
          <Field id="horizon" label="Horizon">
            <Select id="horizon" value={horizon} onChange={(e) => setHorizon(e.target.value === "all" ? "all" : Number(e.target.value))}>
              <option value="all">All horizons</option>
              {horizonOptions().map((h) => <option key={h} value={h}>{h} h ahead</option>)}
            </Select>
          </Field>
        </div>
      </div>

      {pbsId === null && !pbsList.isPending && <Alert kind="info">No PBS is available to you.</Alert>}
      {pbsId !== null && (
        <QueryState query={forecast} loading={<Skeleton blocks={3} height="h-28" />}>
          {(f) => (
            <div className="space-y-4">
              <StatusCards forecast={f} pbsId={pbsId} canTrain={can(user, PERM.FORECAST_TRAIN)} />
              {f.availability === "OK" ? (
                <>
                  <Card title="Actual vs forecast">
                    <QueryState query={actuals} emptyMessage="No actual data in this window.">
                      {(a) => (
                        <div className="space-y-2">
                          {!a.official && <Alert kind="warning">The target definition is {a.target_status}: these actuals are not official demand figures.</Alert>}
                          <ForecastChart points={chartPoints} originMs={originMs} bandLabel={intervalLegend(f.interval_level)} />
                          <p className="text-xs text-slate-600">{chartSummary(chartPoints)}</p>
                          <details className="text-sm">
                            <summary className="cursor-pointer">Actual values as a table</summary>
                            <DataTable data={a.points} columns={actualColumns} caption="Actual demand by hour" />
                          </details>
                        </div>
                      )}
                    </QueryState>
                  </Card>
                  <Card title="Forecast values">
                    <DataTable data={shownPoints} columns={pointColumns} caption="Latest forecast by horizon" />
                  </Card>
                  <Card title="Accuracy of past forecasts (last 14 days)"><AccuracyPanel query={accuracy} /></Card>
                </>
              ) : null}
              <ul className="list-disc pl-5 text-xs text-slate-600">{f.notes.map((n) => <li key={n}>{n}</li>)}</ul>
            </div>
          )}
        </QueryState>
      )}
    </div>
  );
}

function StatusCards({ forecast: f, pbsId, canTrain }: { forecast: PbsForecast; pbsId: number | null; canTrain: boolean }) {
  const fresh = forecastFreshness(f.stale, f.availability);
  const tone = fresh.level === "fresh" ? "good" : fresh.level === "stale" ? "bad" : "neutral";
  return (
    <div className="grid gap-4 md:grid-cols-3">
      <Card title="Model">
        {f.forecast_model ? (
          <dl className="space-y-1 text-sm">
            <div>#{f.forecast_model.id} · {f.forecast_model.algorithm} <Badge tone={statusTone(f.forecast_model.status)}>{f.forecast_model.status}</Badge></div>
            <div>Target: {f.forecast_model.target_name} v{f.forecast_model.target_version}</div>
            <div>Promoted: {formatDateTime(f.forecast_model.promoted_at)}</div>
            <div><Link className="text-blue-800 underline" to={modelEvaluationLink(f.forecast_model.id, pbsId)}>View evaluation</Link></div>
            {f.other_active_models > 0 && <div className="text-xs text-slate-600">{f.other_active_models} other active model(s) for this PBS</div>}
          </dl>
        ) : (
          <div className="space-y-2 text-sm">
            <p>No model is active for this PBS.</p>
            {canTrain && <Link className="text-blue-800 underline" to="/forecasting/training">Request training</Link>}
          </div>
        )}
      </Card>
      <Card title="Last forecast">
        <div className="space-y-1 text-sm">
          <Badge tone={tone}>{fresh.label}</Badge>
          <div>Generated: {formatDateTime(f.generated_at)} ({relativeAge(f.generated_at)})</div>
          <div>Based on data up to: {formatDateTime(f.forecast_origin)}</div>
        </div>
      </Card>
      <Card title="Input data quality">
        {f.data_quality_status ? <Badge tone={statusTone(f.data_quality_status)}>{f.data_quality_status}</Badge> : <span className="text-sm text-slate-600">—</span>}
        {f.data_quality_status && (
          <p className={`mt-2 text-xs ${f.data_quality_status === "OK" ? "text-slate-600" : "text-amber-800"}`}>{qualityExplanation(f.data_quality_status)}</p>
        )}
      </Card>
    </div>
  );
}
