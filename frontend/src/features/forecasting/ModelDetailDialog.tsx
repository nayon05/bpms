import { useQuery } from "@tanstack/react-query";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Dialog } from "../../components/ui/Dialog";
import { useApi } from "../../hooks/useApi";
import { formatDateTime } from "../../lib/format";
import { archiveReasonText, horizonCards, overallRows } from "../../lib/models";

/** Evaluation detail for one model. The numbers come from the stored rolling-origin evaluation, nothing is computed here. */
export function ModelDetailDialog({ modelId, onClose }: { modelId: number | null; onClose: () => void }) {
  const api = useApi();
  const query = useQuery({
    queryKey: ["models", "detail", modelId],
    queryFn: () => api.forecasting.models.get(modelId as number),
    enabled: modelId !== null,
  });
  return (
    <Dialog open={modelId !== null} title={modelId !== null ? `Model #${modelId}` : "Model"} onClose={onClose}>
      <QueryState query={query}>
        {(m) => {
          const s = m.evaluation_summary;
          return (
            <div className="space-y-3 text-sm">
              <p className="flex flex-wrap items-center gap-2">
                <Badge tone={statusTone(m.status)}>{m.status}</Badge>
                <span>{m.algorithm}</span>
                <span className="text-slate-600">data cutoff {formatDateTime(m.data_cutoff)}</span>
              </p>
              <Alert kind="info">
                These figures come from rolling-origin tests on historical data. They describe how the model would have performed on
                that history; they are not a guarantee of future accuracy.
              </Alert>
              {!s ? (
                <Alert kind="warning">No evaluation summary is stored for this model.</Alert>
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-2">
                    {horizonCards(s).map((c) => (
                      <section key={c.horizon} aria-label={c.title} className="rounded border border-slate-300 p-2">
                        <h3 className="font-semibold">{c.title}</h3>
                        {c.available ? (
                          <dl className="mt-1 space-y-0.5">
                            <div className="flex justify-between"><dt>WAPE</dt><dd>{c.wape}</dd></div>
                            <div className="flex justify-between"><dt>MAE</dt><dd>{c.mae}</dd></div>
                            <div className="flex justify-between"><dt>Test rows</dt><dd>{c.n}</dd></div>
                            <div className="flex justify-between"><dt>vs best baseline</dt><dd>{c.improvement}{c.tone === "worse" ? " (worse)" : ""}</dd></div>
                          </dl>
                        ) : (
                          <p className="mt-1 text-slate-600">Not evaluated at this horizon.</p>
                        )}
                      </section>
                    ))}
                  </div>
                  <table className="w-full border-collapse">
                    <caption className="sr-only">Overall evaluation</caption>
                    <tbody>
                      {overallRows(s).map((r) => (
                        <tr key={r.label} className="border-b border-slate-200"><th scope="row" className="py-1 pr-2 text-left font-normal text-slate-700">{r.label}</th><td className="py-1 text-right">{r.value}</td></tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="text-xs text-slate-600">A positive improvement means a lower WAPE than the strongest seasonal baseline.</p>
                  <div>
                    <h3 className="font-semibold">Limitations</h3>
                    {s.limitations.length === 0
                      ? <p className="text-slate-600">None were recorded by the evaluation.</p>
                      : <ul className="list-disc pl-5">{s.limitations.map((l) => <li key={l}>{l}</li>)}</ul>}
                  </div>
                </>
              )}
              <p className="text-xs text-slate-600">
                Dataset hash <code>{m.dataset_hash.slice(0, 12)}</code>
                {m.promoted_at && <> · promoted {formatDateTime(m.promoted_at)}</>}
                {m.archived_at && <> · archived {formatDateTime(m.archived_at)} ({archiveReasonText(m.archive_reason)})</>}
              </p>
              <div className="flex justify-end"><Button variant="secondary" onClick={onClose}>Close</Button></div>
            </div>
          );
        }}
      </QueryState>
    </Dialog>
  );
}
