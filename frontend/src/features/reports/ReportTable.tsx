import type { ColumnDef } from "@tanstack/react-table";
import type { ReportMeta } from "../../api/types";
import { Alert, WarningList } from "../../components/feedback/Alert";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { formatMw, formatPct } from "../../lib/format";
import { csvFilename, exportEntity, reportQuery, rowsToCsv, type Cell, type ColumnSpec, type Entity, type Grain, type HourWindow } from "../../lib/reports";
import { NO_PLACE, type Place } from "../../lib/place";
import { policyCaption } from "../../lib/eligibility";

/** Table cells use the same column specs as the CSV, so the two can never disagree. Gaps render as a dash, never 0. */
export function columnsFor<T>(specs: readonly ColumnSpec<T>[]): ColumnDef<T, unknown>[] {
  return specs.map((s) => col<T>(s.header, (row) => display(s.value(row), s.header)));
}

function display(v: Cell, header: string): string | number {
  if (v === null || v === undefined || v === "") return "\u2014";
  if (typeof v === "number") return v;
  if (/\(%\)/.test(header)) return formatPct(v, 2);
  if (/\(MW/.test(header)) return formatMw(v, 3);
  return v;
}

export function downloadCsv(filename: string, csv: string): void {
  saveBlob(filename, new Blob([csv], { type: "text/csv;charset=utf-8" }));
}

/** Hands a Blob to the browser as a file download. */
export function saveBlob(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function MetaNotes({ meta }: { meta: ReportMeta }) {
  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-600">
        Counting entries with status: <strong>{meta.statuses.join(", ")}</strong>. {policyCaption(meta)} Aggregation: {meta.aggregation.toLowerCase().replace(/_/g, " ")}.
      </p>
      {meta.range_capped_to && <Alert kind="info">Evaluated up to {meta.range_capped_to}. {meta.note}</Alert>}
      <WarningList warnings={meta.warnings} />
    </div>
  );
}

export function ExportButton<T>({ specs, rows, kind, from, to }: { specs: readonly ColumnSpec<T>[]; rows: readonly T[]; kind: string; from: string; to: string }) {
  return (
    <div className="flex items-center gap-2">
      <Button variant="secondary" disabled={rows.length === 0} onClick={() => downloadCsv(csvFilename(kind, from, to), rowsToCsv(specs, rows))}>
        Download visible rows (CSV)
      </Button>
      <span className="text-xs text-slate-600">Exports the {rows.length} row(s) shown on this page only.</span>
    </div>
  );
}

export interface FileExportProps {
  entity: Entity; grain: Grain; from: string; to: string; statuses: readonly string[];
  /** REP-2: the screen's Zone / PBS / Grid / Feeder and hour filters, so the file covers exactly what the screen shows. */
  place?: Place; hours?: HourWindow;
}

/** G1: server-built Excel/PDF of the WHOLE report for the current filters (unlike the CSV button, not just this page). */
export function FileExportButtons({ entity, grain, from, to, statuses, place = NO_PLACE, hours }: FileExportProps) {
  const api = useApi();
  const exportFile = useApiMutation<"xlsx" | "pdf", void>({
    mutationFn: async (format) => {
      const file = await api.reports.exportFile({ ...reportQuery({ from, to, statuses: [...statuses], grain, place, hours }), entity: exportEntity(entity), format });
      saveBlob(file.filename ?? `bpms-${exportEntity(entity)}-${grain.toLowerCase()}-${from}-${to}.${format}`, file.blob);
    },
  });
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="secondary" disabled={exportFile.isPending} onClick={() => exportFile.mutate("xlsx")}>Download full report (Excel)</Button>
        <Button variant="secondary" disabled={exportFile.isPending} onClick={() => exportFile.mutate("pdf")}>Download full report (PDF)</Button>
        <span className="text-xs text-slate-600">Covers every row for the selected period and filters, not only this page.</span>
      </div>
      {exportFile.formError && <Alert kind="error">{exportFile.formError}</Alert>}
    </div>
  );
}

export { DataTable };
