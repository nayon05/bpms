import { useQuery } from "@tanstack/react-query";
import type { Entry } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Dialog } from "../../components/ui/Dialog";
import { useApi } from "../../hooks/useApi";
import { buildTimeline } from "../../lib/entryReview";
import { demandSourceLabel } from "../../lib/entryValidation";
import { formatDateTime, formatMw } from "../../lib/format";
import { entryPeriodLabel } from "../../lib/operationalTime";

const FIELD_NAMES: Record<string, string> = {
  received_from_grid_mw: "Received", local_generation_mw: "Local generation", loadshed_mw: "Load-shedding", demand_mw: "Demand", loss_mw: "System loss",
};

const sourceSuffix = (s: Parameters<typeof demandSourceLabel>[0]): string => {
  const label = demandSourceLabel(s);
  return label ? ` (${label})` : "";
};

/** Append-only history of one entry: who changed what, when and why. */
export function RevisionsDialog({ entry, feederLabel, onClose }: { entry: Entry; feederLabel: string; onClose: () => void }) {
  const api = useApi();
  const query = useQuery({ queryKey: ["entries", "revisions", entry.id], queryFn: () => api.entries.revisions(entry.id) });
  return (
    <Dialog open title={`History: ${feederLabel}, ${entry.entry_date} ${entryPeriodLabel(entry)}`} onClose={onClose}>
      <QueryState query={query} isEmpty={(r) => r.length === 0} emptyMessage="No history recorded.">
        {(revisions) => (
          <ol className="max-h-96 space-y-3 overflow-y-auto">
            {buildTimeline(revisions).map((t) => (
              <li key={t.revisionNo} className="rounded border border-slate-200 p-2 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">#{t.revisionNo}</span>
                  {t.statusFrom && t.statusFrom !== t.statusTo ? <><Badge tone={statusTone(t.statusFrom)}>{t.statusFrom}</Badge><span aria-hidden>→</span></> : null}
                  <Badge tone={statusTone(t.statusTo)}>{t.statusTo}</Badge>
                  {t.lateWrite && <Badge tone="warn">Late entry</Badge>}
                  <span className="text-xs text-slate-600">{formatDateTime(t.recordedAt)}{t.changedBy !== null ? ` · user #${t.changedBy}` : ""}</span>
                  {t.receivedAt && <span className="text-xs text-slate-600">received by the server {formatDateTime(t.receivedAt)}</span>}
                </div>
                {t.reason && <p className="mt-1">Reason: {t.reason}</p>}
                {t.changes.length > 0 ? (
                  <ul className="mt-1 list-disc pl-5">
                    {t.changes.map((c) => <li key={c.field}>{FIELD_NAMES[c.field]}: {formatMw(c.from, 3)}{sourceSuffix(c.fromSource)} → {formatMw(c.to, 3)}{sourceSuffix(c.toSource)}</li>)}
                  </ul>
                ) : <p className="mt-1 text-xs text-slate-600">{t.isFirst ? "Created without values." : "Status change only."}</p>}
              </li>
            ))}
          </ol>
        )}
      </QueryState>
      <div className="mt-3 flex justify-end"><Button variant="secondary" onClick={onClose}>Close</Button></div>
    </Dialog>
  );
}
