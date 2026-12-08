import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { col, DataTable } from "../../components/tables/DataTable";
import { useApi } from "../../hooks/useApi";
import { driftTitle } from "../../lib/drift";
import { driftCardView } from "../../lib/driftMonitoring";
import type { DriftMonitoring } from "../../api/types";
import { formatDateTime } from "../../lib/format";
import {
  lastRunView, overallBanner, queueView, severityLabel, severityMark, sortAlerts, STATUS_POLL_MS, workerRows, type WorkerRowView,
} from "../../lib/pipeline";

function Stat({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div className="rounded border border-slate-300 p-3">
      <dt className="text-xs text-slate-600">{label}</dt>
      <dd className="text-lg font-semibold">{value}</dd>
      {detail && <dd className="text-xs text-slate-600">{detail}</dd>}
    </div>
  );
}

function DriftCard({ drift, asOf }: { drift: DriftMonitoring | undefined; asOf: string }) {
  const v = driftCardView(drift, asOf);
  return (
    <section aria-labelledby="drift-heading" className="space-y-2">
      <h2 id="drift-heading" className="text-lg font-semibold">Model drift monitoring</h2>
      <Alert kind={v.tone === "warning" ? "warning" : "info"} title={v.heading}>{v.text}</Alert>
      <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Stat label="Last successful drift check" value={v.lastSuccess} detail={v.lastSuccessAbsolute} />
        {v.summary && <Stat label="Latest check" value={v.summary} detail={v.checkLine ?? undefined} />}
      </dl>
      {v.truncated && <p className="text-xs text-slate-600">{v.truncated}</p>}
      {v.rows.length > 0 && (
        <ul className="space-y-1" aria-label="Models in the latest drift check">
          {v.rows.map((r) => (
            <li key={r.key} className="rounded border border-slate-300 p-2 text-sm">
              <strong>{r.model}</strong> ({r.pbs}): {r.label}
              <span className="ml-2 text-xs text-slate-500">scored forecasts: {r.scored}</span>
              {r.error && <span className="ml-2 text-xs text-slate-600">{r.error}</span>}
              {r.warnings.length > 0 && (
                <ul className="mt-1 list-disc pl-5">
                  {r.warnings.map((f, i) => <li key={`w${i}`}><span aria-hidden="true">{"\u26A0 "}</span><strong>Advisory warning, {driftTitle(f.code)}:</strong> {f.message}</li>)}
                </ul>
              )}
              {r.notes.length > 0 && (
                <ul className="mt-1 list-disc pl-5 text-slate-700">
                  {r.notes.map((f, i) => <li key={`n${i}`}><strong>Note, {driftTitle(f.code)}:</strong> {f.message}</li>)}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-slate-600">{v.advisory}</p>
    </section>
  );
}

export function PipelineStatusPage() {
  const api = useApi();
  const query = useQuery({
    queryKey: ["pipeline-status"],
    queryFn: () => api.forecasting.status(),
    refetchInterval: STATUS_POLL_MS,
  });

  const workerColumns = [
    col<WorkerRowView>("Worker", (w) => w.id),
    col<WorkerRowView>("Handles", (w) => w.jobTypes),
    col<WorkerRowView>("Last seen", (w) => <span title={w.lastSeenAbsolute}>{w.lastSeen} ({w.lastSeenAbsolute})</span>),
    col<WorkerRowView>("Now", (w) => w.current),
  ];

  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Pipeline status</h1>
      <p className="text-sm text-slate-600">
        State of the background worker, the job queue and the forecast schedule. Alerts are raised by the server; an empty alert list is
        not a guarantee that forecasts are correct, only that no rule fired.
      </p>
      {query.isError && (
        <Alert kind="error" title="Monitoring is unavailable">
          The pipeline status could not be refreshed, so its health cannot be confirmed right now. Do not read the absence of alerts below as good news.
        </Alert>
      )}
      <QueryState query={query}>
        {(s) => {
          const banner = overallBanner(s);
          const forecast = lastRunView(s.last_forecast_success, s.as_of);
          const train = lastRunView(s.last_train_success, s.as_of);
          const scan = lastRunView(s.last_anomaly_scan_success, s.as_of);
          const queue = queueView(s.queue, s.as_of);
          const alerts = sortAlerts(s.alerts);
          return (
            <div className="space-y-4">
              <Alert kind={banner.tone === "critical" ? "error" : banner.tone === "warning" ? "warning" : "info"}>{banner.text}</Alert>
              <p className="text-xs text-slate-600">
                As of {formatDateTime(s.as_of)} (server time). Refreshes every {STATUS_POLL_MS / 1000} seconds while this page is open.
              </p>

              <dl className="grid grid-cols-2 gap-3 lg:grid-cols-6">
                <Stat label="Active models" value={String(s.active_models)} />
                <Stat label="Last successful forecast" value={forecast.text} detail={forecast.absolute} />
                <Stat label="Last successful training" value={train.text} detail={train.absolute} />
                <Stat label="Last data-flag scan" value={scan.text} detail={scan.absolute} />
                <Stat label="Jobs ready to run" value={queue.ready} detail={queue.oldestWait} />
                <Stat label="Failed jobs, last 24 h" value={queue.failed24h} />
              </dl>

              <section aria-labelledby="alerts-heading">
                <h2 id="alerts-heading" className="mb-1 text-lg font-semibold">Alerts</h2>
                {alerts.length === 0 ? (
                  <p className="text-sm text-slate-600">No alerts are currently raised.</p>
                ) : (
                  <ul className="space-y-1">
                    {alerts.map((a) => (
                      <li key={a.code} className="rounded border border-slate-300 p-2 text-sm">
                        <span aria-hidden="true">{severityMark(a.severity)} </span>
                        <strong>{severityLabel(a.severity)}:</strong> {a.message}
                        <span className="ml-2 text-xs text-slate-500">{a.code}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <DriftCard drift={s.drift} asOf={s.as_of} />

              <section aria-labelledby="workers-heading">
                <h2 id="workers-heading" className="mb-1 text-lg font-semibold">Workers</h2>
                {s.workers.length === 0
                  ? <p className="text-sm text-slate-600">No worker has reported. Queued and scheduled work will not run until one starts.</p>
                  : <DataTable data={workerRows(s.workers, s.as_of)} columns={workerColumns} caption="Workers" />}
                <p className="mt-1 text-xs text-slate-600">
                  The server raises an alert when no worker has reported recently; this table only shows when each one was last seen.
                </p>
              </section>

              <p className="text-sm">
                <Link className="text-blue-800 underline" to="/forecasting/training">Training runs</Link>
                {" · "}
                <Link className="text-blue-800 underline" to="/forecasting/models">Models</Link>
              </p>
            </div>
          );
        }}
      </QueryState>
    </div>
  );
}
