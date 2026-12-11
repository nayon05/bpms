import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import type { TrainingRun } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Badge, statusTone } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { labelMap, useAllPbs, useFeeders } from "../../hooks/useLookups";
import { usePaging } from "../../hooks/usePaging";
import { formatDate, formatDateTime } from "../../lib/format";
import { can, PERM } from "../../lib/permissions";
import { pollInterval, runDuration, runOutcome, subjectLabel } from "../../lib/training";
import { canSeeHolidayCoverage } from "../../lib/holidayCoverage";
import { HolidayCoverageCard } from "./HolidayCoverageCard";
import { TrainingRequestDialog } from "./TrainingRequestDialog";

const RUN_STATUSES = ["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"] as const;
const POLL_MS = 5000;

export function TrainingRunsPage() {
  const api = useApi();
  const user = useCurrentUser();
  const canTrain = can(user, PERM.FORECAST_TRAIN);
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
  const [requesting, setRequesting] = useState(false);

  const query = useQuery({
    queryKey: ["training-runs", { limit, offset, status, pbsId }],
    queryFn: () => api.forecasting.trainingRuns.list({ limit, offset, ...(status ? { status_filter: status } : {}), ...(pbsId !== null ? { pbs_id: pbsId } : {}) }),
    placeholderData: keepPreviousData,
    // Poll only while a run on the current page can still change; stops by itself when all are finished.
    refetchInterval: (q) => pollInterval(q.state.data?.items, POLL_MS),
  });
  const polling = pollInterval(query.data?.items, POLL_MS) !== false;

  const columns = [
    col<TrainingRun>("Run", (r) => <>#{r.id}</>),
    col<TrainingRun>("Subject", (r) => subjectLabel(r, pbsNames, feederNames)),
    col<TrainingRun>("Target", (r) => <>#{r.target_definition_id}</>),
    col<TrainingRun>("Model", (r) => r.model_name),
    col<TrainingRun>("History", (r) => <>{formatDate(r.date_from)} to {formatDate(r.date_to)}</>),
    col<TrainingRun>("Status", (r) => <Badge tone={statusTone(r.status)}>{r.status}</Badge>),
    col<TrainingRun>("Outcome", (r) => (
      <span>
        {runOutcome(r)}
        {r.status === "SUCCEEDED" && r.model_version_id !== null && <> <Link className="text-blue-800 underline" to="/forecasting/models">Open models</Link></>}
      </span>
    )),
    col<TrainingRun>("Requested", (r) => formatDateTime(r.created_at)),
    col<TrainingRun>("Duration", (r) => runDuration(r)),
  ];

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Training runs</h1>
        {canTrain && <Button onClick={() => setRequesting(true)}>Request training</Button>}
      </div>
      <p className="text-sm text-slate-600">
        Training is executed by a background worker and always produces a candidate model. Candidates are promoted separately, against explicit criteria.
        {!canTrain && " You can follow runs here but not start them."}
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <Field id="runs-status" label="Status">
          <Select id="runs-status" value={status} onChange={(e) => setFilter("status", e.target.value)}>
            <option value="">All statuses</option>
            {RUN_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
        </Field>
        <Field id="runs-pbs" label="PBS">
          <Select id="runs-pbs" value={pbsId === null ? "" : String(pbsId)} onChange={(e) => setFilter("pbs", e.target.value)}>
            <option value="">All PBS</option>
            {(pbsList.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code} {p.name}</option>)}
          </Select>
        </Field>
      </div>
      {polling && <p role="status" className="text-xs text-slate-600">A run is in progress. This list refreshes every {POLL_MS / 1000} seconds.</p>}

      <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage="No training runs match these filters.">
        {(p) => (
          <>
            <DataTable data={p.items} columns={columns} caption="Training runs" />
            <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
          </>
        )}
      </QueryState>

      {canSeeHolidayCoverage(user) && <HolidayCoverageCard />}
      {canTrain && <TrainingRequestDialog open={requesting} onClose={() => setRequesting(false)} />}
    </div>
  );
}
