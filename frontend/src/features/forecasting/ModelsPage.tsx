import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { ModelOut } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Select } from "../../components/ui/Input";
import { MODEL_STATUSES } from "../../contract/generated";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { labelMap, useAllPbs, useFeeders } from "../../hooks/useLookups";
import { usePaging } from "../../hooks/usePaging";
import { formatDateTime, formatRatioPct } from "../../lib/format";
import { formatImprovement, modelActions, REJECT_REASON_MIN } from "../../lib/models";
import { subjectLabel } from "../../lib/training";
import { ModelDetailDialog } from "./ModelDetailDialog";
import { PromoteDialog } from "./PromoteDialog";

const DASH = "\u2014";

export function ModelsPage() {
  const api = useApi();
  const user = useCurrentUser();
  const { limit, offset, setOffset, params, setParams } = usePaging();
  const status = params.get("status") ?? "";
  const pbsParam = params.get("pbs") ?? "";
  const pbsId = /^\d+$/.test(pbsParam) ? Number(pbsParam) : null;

  const setFilter = (key: "status" | "pbs", value: string) =>
    setParams((p) => { const next = new URLSearchParams(p); if (value) next.set(key, value); else next.delete(key); next.delete("offset"); return next; }, { replace: true });

  const pbsList = useAllPbs();
  const pbsNames = labelMap(pbsList.data, (p) => `${p.code} ${p.name}`);
  // GF: feeder models and runs exist only for all-PBS accounts, so only they need feeder names
  const feederList = useFeeders(user?.scope === "ALL");
  const feederNames = labelMap(feederList.data, (f) => `${f.code} ${f.name}`);

  const query = useQuery({
    queryKey: ["models", "list", { limit, offset, status, pbsId }],
    queryFn: () => api.forecasting.models.list({ limit, offset, ...(status ? { status_filter: status } : {}), ...(pbsId !== null ? { pbs_id: pbsId } : {}) }),
    placeholderData: keepPreviousData,
  });

  // The open detail dialog lives in the URL (?model=ID) so the dashboard can link straight to a model's evaluation.
  const modelParam = params.get("model") ?? "";
  const detailId = /^\d+$/.test(modelParam) && Number(modelParam) >= 1 ? Number(modelParam) : null;
  const setDetailId = (id: number | null) =>
    setParams((p) => { const next = new URLSearchParams(p); if (id === null) next.delete("model"); else next.set("model", String(id)); return next; }, { replace: true });
  const [promoting, setPromoting] = useState<ModelOut | null>(null);
  const [rollingBack, setRollingBack] = useState<ModelOut | null>(null);
  const [rejecting, setRejecting] = useState<ModelOut | null>(null);

  const invalidate = [["models"], ["forecast"], ["overview"], ["pipeline-status"]];
  const rollback = useApiMutation<ModelOut, ModelOut>({
    mutationFn: (m) => api.forecasting.models.rollback(m.id),
    invalidate,
    successMessage: "Rolled back: the previous model is active again.",
    onSuccess: () => setRollingBack(null),
  });
  const reject = useApiMutation<{ model: ModelOut; reason: string }, ModelOut>({
    mutationFn: ({ model, reason }) => api.forecasting.models.reject(model.id, reason),
    invalidate,
    successMessage: "The candidate was rejected.",
    onSuccess: () => setRejecting(null),
  });

  const columns = [
    col<ModelOut>("Model", (m) => <>#{m.id}</>),
    col<ModelOut>("Subject", (m) => subjectLabel(m, pbsNames, feederNames)),
    col<ModelOut>("Algorithm", (m) => m.algorithm),
    col<ModelOut>("Status", (m) => <Badge tone={statusTone(m.status)}>{m.status}</Badge>),
    col<ModelOut>("WAPE", (m) => formatRatioPct(m.evaluation_summary?.candidate.wape)),
    col<ModelOut>("vs baseline", (m) => formatImprovement(m.evaluation_summary?.improvement_vs_best_baseline_pct)),
    col<ModelOut>("Folds", (m) => m.evaluation_summary?.n_folds_used ?? DASH),
    col<ModelOut>("Data cutoff", (m) => formatDateTime(m.data_cutoff)),
    col<ModelOut>("Promoted", (m) => formatDateTime(m.promoted_at)),
    col<ModelOut>("Actions", (m) => {
      const actions = modelActions(m, user);
      return (
        <div className="flex flex-wrap gap-1">
          <Button variant="ghost" onClick={() => setDetailId(m.id)} aria-label={`Details of model ${m.id}`}>Details</Button>
          {actions.includes("PROMOTE") && <Button variant="ghost" onClick={() => setPromoting(m)} aria-label={`Promote model ${m.id}`}>Promote</Button>}
          {actions.includes("REJECT") && <Button variant="ghost" onClick={() => { reject.clearError(); setRejecting(m); }} aria-label={`Reject model ${m.id}`}>Reject</Button>}
          {actions.includes("ROLLBACK") && <Button variant="ghost" onClick={() => { rollback.clearError(); setRollingBack(m); }} aria-label={`Roll back model ${m.id}`}>Roll back</Button>}
        </div>
      );
    }),
  ];

  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Forecast models</h1>
      <p className="text-sm text-slate-600">
        Training creates a candidate. A candidate only produces forecasts after it is promoted against explicit acceptance criteria.
        Evaluation figures come from rolling-origin tests on historical data and are not a guarantee.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <Field id="models-status" label="Status">
          <Select id="models-status" value={status} onChange={(e) => setFilter("status", e.target.value)}>
            <option value="">All statuses</option>
            {MODEL_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
        </Field>
        <Field id="models-pbs" label="PBS">
          <Select id="models-pbs" value={pbsId === null ? "" : String(pbsId)} onChange={(e) => setFilter("pbs", e.target.value)}>
            <option value="">All PBS</option>
            {(pbsList.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code} {p.name}</option>)}
          </Select>
        </Field>
      </div>

      <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage="No models match these filters.">
        {(p) => (
          <>
            <DataTable data={p.items} columns={columns} caption="Forecast models" />
            <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
          </>
        )}
      </QueryState>

      <ModelDetailDialog modelId={detailId} onClose={() => setDetailId(null)} />
      <PromoteDialog model={promoting} onClose={() => setPromoting(null)} />
      <ConfirmDialog
        open={rollingBack !== null}
        title="Roll back model"
        message={rollingBack ? `Archive model #${rollingBack.id} and make the version it replaced (#${rollingBack.supersedes_id ?? "?"}) the active model again?` : ""}
        confirmLabel="Roll back"
        danger
        pending={rollback.isPending}
        error={rollback.formError}
        onCancel={() => setRollingBack(null)}
        onConfirm={() => rollingBack && rollback.mutate(rollingBack)}
      />
      <ConfirmDialog
        open={rejecting !== null}
        title="Reject candidate"
        message={rejecting ? `Reject candidate #${rejecting.id}? It will never be promoted.` : ""}
        confirmLabel="Reject"
        danger
        requireReason
        minReasonLength={REJECT_REASON_MIN}
        pending={reject.isPending}
        error={reject.formError}
        onCancel={() => setRejecting(null)}
        onConfirm={(reason) => rejecting && reason && reject.mutate({ model: rejecting, reason })}
      />
    </div>
  );
}
