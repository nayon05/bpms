import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { Anomaly } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { labelMap, useAllPbs, useFeeders } from "../../hooks/useLookups";
import { usePaging } from "../../hooks/usePaging";
import {
  ANOMALY_MEASURES, ANOMALY_RULES, anomalyQuery, canReviewAnomaly, describeAnomaly, DISCLAIMER, filterProblem,
  measureLabel, readFilters, ruleLabel, statusTone, writeFilter, type AnomalyFilters,
} from "../../lib/anomalies";
import { formatDateTime } from "../../lib/format";
import { prettyEnum } from "../../lib/format";
import { canConfigureFlatRun } from "../../lib/flatRun";
import { FlatRunCard } from "./FlatRunCard";
import { ReviewDialog } from "./ReviewDialog";

export function AnomaliesPage() {
  const api = useApi();
  const user = useCurrentUser();
  const { limit, offset, setOffset, params, setParams } = usePaging();
  const filters = readFilters(params);
  const problem = filterProblem(filters);
  const setFilter = (key: keyof AnomalyFilters, value: string) =>
    setParams((p) => writeFilter(p, key, value), { replace: true });

  const pbsList = useAllPbs();
  const feeders = useFeeders();
  const pbsNames = labelMap(pbsList.data, (p) => `${p.code} ${p.name}`);
  const feederNames = labelMap(feeders.data, (f) => f.code);
  const [reviewing, setReviewing] = useState<Anomaly | null>(null);

  const query = useQuery({
    queryKey: ["anomalies", { limit, offset, ...filters }],
    queryFn: () => api.anomalies.list({ limit, offset, ...anomalyQuery(filters) }),
    placeholderData: keepPreviousData,
    enabled: problem === null, // an invalid date range never reaches the server
  });

  const columns = [
    col<Anomaly>("Slot (as entered)", (a) => formatDateTime(a.ts_start)),
    col<Anomaly>("PBS", (a) => pbsNames.get(a.pbs_id) ?? `PBS ${a.pbs_id}`),
    col<Anomaly>("Feeder", (a) => (a.feeder_id === null ? "\u2014" : (feederNames.get(a.feeder_id) ?? `Feeder ${a.feeder_id}`))),
    col<Anomaly>("Measure", (a) => measureLabel(a.measure)),
    col<Anomaly>("What was flagged", (a) => (
      <span><span className="font-medium">{ruleLabel(a.rule)}.</span> {describeAnomaly(a)}</span>
    )),
    col<Anomaly>("Status", (a) => <Badge tone={statusTone(a.status)}>{prettyEnum(a.status)}</Badge>),
    col<Anomaly>("Review", (a) => (
      a.status !== "OPEN" ? (
        <span className="text-xs text-slate-700">{a.review_note ?? "\u2014"}{a.reviewed_at && <> ({formatDateTime(a.reviewed_at)})</>}</span>
      ) : canReviewAnomaly(user, a) ? (
        <Button variant="ghost" aria-label={`Review flag ${a.id}`} onClick={() => setReviewing(a)}>Review</Button>
      ) : (
        <span className="text-xs text-slate-600">Needs a reviewer</span>
      )
    )),
  ];

  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Data flags</h1>
      <p className="text-sm text-slate-600">{DISCLAIMER}</p>
      <div className="flex flex-wrap items-end gap-3">
        <Field id="flag-status" label="Status">
          <Select id="flag-status" value={filters.status} onChange={(e) => setFilter("status", e.target.value)}>
            <option value="OPEN">Open</option>
            <option value="DISMISSED">Dismissed</option>
            <option value="CONFIRMED">Confirmed</option>
            <option value="ALL">All</option>
          </Select>
        </Field>
        <Field id="flag-rule" label="Kind">
          <Select id="flag-rule" value={filters.rule} onChange={(e) => setFilter("rule", e.target.value)}>
            <option value="">All kinds</option>
            {ANOMALY_RULES.map((r) => <option key={r} value={r}>{ruleLabel(r)}</option>)}
          </Select>
        </Field>
        <Field id="flag-measure" label="Measure">
          <Select id="flag-measure" value={filters.measure} onChange={(e) => setFilter("measure", e.target.value)}>
            <option value="">All measures</option>
            {ANOMALY_MEASURES.map((m) => <option key={m} value={m}>{measureLabel(m)}</option>)}
          </Select>
        </Field>
        {(pbsList.data ?? []).length > 1 && (
          <Field id="flag-pbs" label="PBS">
            <Select id="flag-pbs" value={filters.pbsId === null ? "" : String(filters.pbsId)} onChange={(e) => setFilter("pbsId", e.target.value)}>
              <option value="">All PBS</option>
              {(pbsList.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code} {p.name}</option>)}
            </Select>
          </Field>
        )}
        <Field id="flag-from" label="From">
          <Input id="flag-from" type="date" value={filters.dateFrom} onChange={(e) => setFilter("dateFrom", e.target.value)} />
        </Field>
        <Field id="flag-to" label="To">
          <Input id="flag-to" type="date" value={filters.dateTo} onChange={(e) => setFilter("dateTo", e.target.value)} />
        </Field>
      </div>
      {problem && <p role="alert" className="text-sm text-red-700">{problem}</p>}

      {problem === null && (
        <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage="No flags match these filters.">
          {(p) => (
            <>
              <DataTable data={p.items} columns={columns} caption="Data flags" />
              <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
            </>
          )}
        </QueryState>
      )}

      {canConfigureFlatRun(user) && <FlatRunCard />}

      <ReviewDialog
        anomaly={reviewing}
        onClose={() => setReviewing(null)}
        pbsName={reviewing ? (pbsNames.get(reviewing.pbs_id) ?? `PBS ${reviewing.pbs_id}`) : ""}
        feederName={reviewing && reviewing.feeder_id !== null ? (feederNames.get(reviewing.feeder_id) ?? `Feeder ${reviewing.feeder_id}`) : "\u2014"}
      />
    </div>
  );
}
