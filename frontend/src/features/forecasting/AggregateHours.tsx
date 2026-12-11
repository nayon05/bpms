// One hourly table for every feeder-based aggregate (Grid, Zone, BREB; decisions GF-10..GF-15). Shows exactly what the server sent:
// status, value (a PARTIAL value is never called a total), feeder coverage, missing feeders with their PBS, each child group's own
// status, the feeder values that were summed and any unassigned feeder forecast that was excluded. No arithmetic, no intervals.
import type { AggHour, AggSummary } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { col, DataTable } from "../../components/tables/DataTable";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Card } from "../../components/ui/Card";
import {
  aggBreakdown, aggContributions, aggCoverage, aggExcluded, aggMissing, aggValueCaption, hourLabel, STATUS_LABEL, type AggLevel,
} from "../../lib/aggregateForecast";
import { formatMw } from "../../lib/format";

export function aggregateColumns(level: AggLevel, breakdownLabel: string | null) {
  const cols = [
    col<AggHour>("Hour (Asia/Dhaka)", (h) => hourLabel(h.local_hour)),
    col<AggHour>("Status", (h) => <Badge tone={statusTone(h.status)}>{STATUS_LABEL[h.status]}</Badge>),
    col<AggHour>("Forecast (MW)", (h) => (
      <div>
        <div className={h.status === "PARTIAL" ? "italic text-amber-900" : ""}>{h.forecast_mw === null ? "—" : formatMw(h.forecast_mw, 3)}</div>
        <div className="text-xs text-slate-600">{aggValueCaption({ ...h, value: h.forecast_mw }, level)}</div>
      </div>
    )),
    col<AggHour>("Feeders with a forecast", (h) => aggCoverage(h)),
    col<AggHour>("Missing feeders (PBS)", (h) => aggMissing(h.missing_feeders)),
  ];
  if (breakdownLabel) cols.push(col<AggHour>(breakdownLabel, (h) => <span className="text-xs">{aggBreakdown(h.breakdown)}</span>));
  cols.push(col<AggHour>("Feeder values (MW)", (h) => <span className="text-xs">{aggContributions(h.sources)}</span>));
  return cols;
}

export function HoursSummaryCard({ summary }: { summary: AggSummary }) {
  return (
    <Card title="Hours">
      <ul className="space-y-1 text-sm">
        <li><Badge tone="good">Complete</Badge> {summary.complete_hours}</li>
        <li><Badge tone="warn">Partial</Badge> {summary.partial_hours}</li>
        <li><Badge tone="bad">Missing</Badge> {summary.missing_hours}</li>
      </ul>
    </Card>
  );
}

/** GF-9a: listed only when some feeder forecast was excluded for lack of a PBS assignment. */
export function ExcludedNotice({ hours }: { hours: AggHour[] }) {
  const rows = hours.filter((h) => h.excluded_unassigned.length > 0);
  if (rows.length === 0) return null;
  return (
    <Alert kind="info" title="Forecasts of unassigned feeders were left out">
      These feeders had no PBS assignment in the hours shown, so their forecasts count in no total:
      <ul className="mt-1 list-disc pl-5">
        {rows.map((h) => <li key={h.hour_start_at}>{hourLabel(h.local_hour)}: {aggExcluded(h.excluded_unassigned)}</li>)}
      </ul>
    </Alert>
  );
}

export function AggregateHourTable({ hours, level, breakdownLabel, caption }: { hours: AggHour[]; level: AggLevel; breakdownLabel: string | null; caption: string }) {
  return <DataTable data={hours} columns={aggregateColumns(level, breakdownLabel)} caption={caption} />;
}
