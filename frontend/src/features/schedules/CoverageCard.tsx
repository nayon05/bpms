import { useQuery } from "@tanstack/react-query";
import type { ScheduleCoverage, UnscheduledPbs } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { col, DataTable } from "../../components/tables/DataTable";
import { useApi } from "../../hooks/useApi";
import { coverageDetail, coverageKindLabel, coverageStatusLabel, coverageSummary, coverageTruncated } from "../../lib/coverage";

/**
 * U-7: which PBS have no schedule today, and why. A PBS is never given a schedule automatically, so the absence is shown here and an
 * administrator assigns one explicitly (operational: the assignments section below; TOU: through the API until the TOU
 * administration screens exist). This card only reads.
 */
export function CoverageCard() {
  return (
    <section aria-labelledby="coverage-h" className="space-y-3">
      <h2 id="coverage-h" className="font-medium">PBS without a schedule</h2>
      <CoverageSection kind="OPERATIONAL" />
      <CoverageSection kind="TOU" />
    </section>
  );
}

const LIMIT = 50;

function CoverageSection({ kind }: { kind: ScheduleCoverage["kind"] }) {
  const api = useApi();
  const q = useQuery({ queryKey: ["schedules", "coverage", kind], queryFn: () => api.schedules.coverage({ kind, limit: LIMIT }) });
  const columns = [
    col<UnscheduledPbs>("Code", (i) => i.code),
    col<UnscheduledPbs>("PBS", (i) => i.name),
    col<UnscheduledPbs>("Status", (i) => coverageStatusLabel(i.status)),
    col<UnscheduledPbs>("Detail", (i) => coverageDetail(i)),
  ];
  return (
    <div className="space-y-1">
      <h3 className="text-sm font-medium">{coverageKindLabel(kind)}</h3>
      <QueryState query={q}>
        {(c) => (
          <>
            <p className="text-sm text-slate-700" role="status">{coverageSummary(c)}</p>
            {c.items.length > 0 && <DataTable data={c.items} columns={columns} caption={`PBS without a schedule: ${coverageKindLabel(kind)}`} />}
            {coverageTruncated(c) && <p className="text-xs text-slate-600">Showing the first {c.items.length} of {c.unscheduled_total}.</p>}
          </>
        )}
      </QueryState>
    </div>
  );
}
