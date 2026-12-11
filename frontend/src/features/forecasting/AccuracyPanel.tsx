import type { UseQueryResult } from "@tanstack/react-query";
import type { Accuracy, AccuracyGroup } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Alert, WarningList } from "../../components/feedback/Alert";
import { col, DataTable } from "../../components/tables/DataTable";
import { Badge } from "../../components/ui/Badge";
import { driftLine, driftTitle, splitDrift } from "../../lib/drift";
import { formatIntervalCoverage, formatMw, formatPct, formatRatioPct } from "../../lib/format";

const columns = [
  // GF-14: a PBS is scored as the sum of its feeder forecasts, which no single model produced
  col<AccuracyGroup>("Model", (g) => (g.model_version_id === null ? "Sum of feeder forecasts" : `#${g.model_version_id} (${g.algorithm})`)),
  col<AccuracyGroup>("Horizon", (g) => (g.horizon_hours === null ? "All" : `${g.horizon_hours} h`)),
  col<AccuracyGroup>("Forecasts", (g) => g.n_forecasts),
  col<AccuracyGroup>("Matched", (g) => `${g.n_matched} (${formatPct(g.matched_pct)})`),
  col<AccuracyGroup>("MAE (MW)", (g) => formatMw(g.mae, 2)),
  col<AccuracyGroup>("RMSE (MW)", (g) => formatMw(g.rmse, 2)),
  col<AccuracyGroup>("WAPE", (g) => formatRatioPct(g.wape)),
  col<AccuracyGroup>("Bias", (g) => formatPct(g.bias_pct)),
  col<AccuracyGroup>("Interval coverage", (g) => formatIntervalCoverage(g)),
  // GF-15: hours where a feeder forecast was missing are never scored; say how many were left out
  col<AccuracyGroup>("Partial hours left out", (g) => (g.model_version_id === null ? (g.incomplete_hours_excluded ?? 0) : "—")),
  col<AccuracyGroup>("Sample", (g) => (g.small_sample ? <Badge tone="warn">Small sample</Badge> : <Badge>OK</Badge>)),
];

export function AccuracyPanel({ query }: { query: UseQueryResult<Accuracy> }) {
  return (
    <QueryState query={query} isEmpty={(a) => a.groups.length === 0} emptyMessage="No finished forecast intervals to score in this period yet.">
      {(a) => {
        const { warnings, notes } = splitDrift(a.drift);
        return (
        <div className="space-y-2">
          <p className="text-xs text-slate-600">{a.date_from} to {a.date_to}. Pending (interval not finished): {a.forecasts_pending}.</p>
          <DataTable data={a.groups} columns={columns} caption="Forecast accuracy by model and horizon" />
          {warnings.length > 0 && (
            <Alert kind="warning" title="Possible model drift (advisory)">
              <ul className="list-disc space-y-1 pl-5">
                {warnings.map((f) => <li key={`${f.model_version_id}-${f.code}`}><strong>{driftTitle(f.code)}.</strong> {driftLine(f)}</li>)}
              </ul>
              <p className="mt-2 text-xs">A prompt to look, not a conclusion: nothing was changed or blocked. One window can be unusual for ordinary reasons (a holiday, an outage, a short window).</p>
            </Alert>
          )}
          {notes.length > 0 && (
            <ul className="space-y-0.5 text-xs text-slate-600">
              {notes.map((f) => <li key={`${f.model_version_id}-${f.code}`}>{driftLine(f)}</li>)}
            </ul>
          )}
          <WarningList warnings={a.warnings} />
        </div>
        );
      }}
    </QueryState>
  );
}
