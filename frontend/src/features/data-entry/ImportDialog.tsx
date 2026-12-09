import { useMemo, useState } from "react";
import type { Feeder } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { Button } from "../../components/ui/Button";
import { Dialog } from "../../components/ui/Dialog";
import { Input, Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { chunk, mergeBulk, type SaveSummary } from "../../lib/entryGrid";
import { MAX_LATE_REASON, MIN_LATE_REASON, opensAtLabel } from "../../lib/operationalTime";
import {
  importPeriodTemplateCsv, importTemplateCsv, parseEntryImport, type ImportFeeder, type ImportReport,
} from "../../lib/entryImport";
import { formatHourLabel } from "../../lib/format";
import type { BulkWireItem } from "../../lib/entryValidation";

const MAX_FILE_BYTES = 5 * 1024 * 1024;
const MAX_LISTED_PROBLEMS = 50;

interface Props {
  open: boolean;
  onClose: () => void;
  feeders: readonly Feeder[];
  gridCodes: ReadonlyMap<number, string>;
  allowDemand: boolean;
  chunkSize: number;
}

/** Blob.text() is missing in some older environments; fall back to FileReader. */
function readFileText(file: File): Promise<string> {
  if (typeof file.text === "function") return file.text();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

/** How a rejected row names its period: the hour on the standard grid, otherwise the start time in Asia/Dhaka. */
function itemPeriodLabel(item: BulkWireItem): string {
  if ("period_start_at" in item) return `period starting ${opensAtLabel(item.period_start_at, "Asia/Dhaka") || item.period_start_at}`;
  return formatHourLabel(item.entry_hour);
}

function downloadTemplate(byPeriod: boolean): void {
  const blob = new Blob([byPeriod ? importPeriodTemplateCsv() : importTemplateCsv()], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = byPeriod ? "period-entries-template.csv" : "hourly-entries-template.csv";
  link.click();
  URL.revokeObjectURL(url);
}

export function ImportDialog({ open, onClose, feeders, gridCodes, allowDemand, chunkSize }: Props) {
  const api = useApi();
  const [fileName, setFileName] = useState<string | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [saved, setSaved] = useState<SaveSummary<BulkWireItem> | null>(null);
  // Optional and request-level: the server uses it only for rows that turn out to be late (their hour's entry window has closed).
  const [lateReason, setLateReason] = useState("");
  const reasonTooLong = lateReason.trim().length > MAX_LATE_REASON;
  const reasonTooShort = lateReason.trim().length > 0 && lateReason.trim().length < MIN_LATE_REASON;   // optional, but if given it must be usable
  const reasonBad = reasonTooLong || reasonTooShort;

  const importFeeders = useMemo<ImportFeeder[]>(
    () => feeders.map((f) => {
      const gridCode = gridCodes.get(f.grid_id);
      const base = { id: f.id, code: f.code };
      return gridCode === undefined ? base : { ...base, gridCode };
    }),
    [feeders, gridCodes],
  );
  const feederName = (id: number): string => {
    const f = feeders.find((x) => x.id === id);
    return f ? `${gridCodes.get(f.grid_id) ?? "?"} / ${f.code}` : `Feeder #${id}`;
  };

  const importMutation = useApiMutation<BulkWireItem[], SaveSummary<BulkWireItem>>({
    mutationFn: async (items) => {
      const chunks = chunk(items, chunkSize);
      const responses = [];
      // sequential, at most `chunkSize` (the server batch limit) items per request
      for (const c of chunks) responses.push(await api.entries.bulk(c, lateReason.trim() || undefined));
      return mergeBulk(responses, chunks);
    },
    invalidate: [["entry-grid"]],
    onSuccess: (summary) => setSaved(summary),
  });

  const reset = (): void => {
    setFileName(null);
    setReport(null);
    setReadError(null);
    setSaved(null);
    importMutation.reset();
    importMutation.clearError();
  };
  const close = (): void => {
    reset();
    setLateReason("");
    onClose();
  };

  async function onFile(file: File | undefined): Promise<void> {
    reset();
    if (!file) return;
    setFileName(file.name);
    if (file.size > MAX_FILE_BYTES) {
      setReadError(`File is too large (${Math.ceil(file.size / 1024)} kB, limit 5120 kB).`);
      return;
    }
    try {
      const text = await readFileText(file);
      setReport(parseEntryImport(text, { feeders: importFeeders, allowDemand }));
    } catch {
      setReadError("The file could not be read.");
    }
  }

  const listed = report?.problems.slice(0, MAX_LISTED_PROBLEMS) ?? [];
  const hidden = (report?.problems.length ?? 0) - listed.length;
  const busy = importMutation.isPending;
  const skippedNote = report && report.skippedEmpty > 0
    ? `, ${report.skippedEmpty} row(s) with no values skipped`
    : "";

  return (
    <Dialog open={open} title="Import hourly entries from CSV" onClose={close}>
      <div className="space-y-3 text-sm">
        <p>
          One row per feeder and period. Columns: <code>feeder_code</code> (or{" "}
          <code>feeder_id</code>), <code>date</code> (the operational date, YYYY-MM-DD), <code>hour</code> (0-23) and the
          value columns. Use <code>GRID/FEEDER</code> when a feeder code exists in several grids.
          For a PBS whose schedule is not hourly from 00:00, replace <code>hour</code> with{" "}
          <code>period_start</code>: the period's start time with its offset, for example{" "}
          <code>2026-12-10T06:30+06:00</code> (labels by end time do not change it).
          Blank value cells are left unchanged; an import never clears a value. Entries that are
          no longer drafts are never overwritten.
        </p>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => downloadTemplate(false)}>Download template (hourly)</Button>
          <Button variant="secondary" onClick={() => downloadTemplate(true)}>Download template (by period start)</Button>
        </div>
        <div>
          <label htmlFor="import-file" className="mb-1 block font-medium">CSV file</label>
          <Input
            id="import-file" type="file" accept=".csv,text/csv" disabled={busy}
            onChange={(e) => void onFile(e.target.files?.[0])}
          />
        </div>
        <div>
          <label htmlFor="import-late-reason" className="mb-1 block font-medium">Reason for late rows (optional)</label>
          <Textarea
            id="import-late-reason" rows={2} value={lateReason} disabled={busy} aria-invalid={reasonBad}
            aria-describedby="import-late-reason-help" onChange={(e) => setLateReason(e.target.value)}
          />
          <p id="import-late-reason-help" className={`mt-1 text-xs ${reasonBad ? "text-red-700" : "text-slate-600"}`}>
            {reasonTooLong
              ? `The reason is too long (limit ${MAX_LATE_REASON} characters).`
              : reasonTooShort
                ? `The reason is too short (at least ${MIN_LATE_REASON} characters, or leave it empty).`
              : `A reason has ${MIN_LATE_REASON} to ${MAX_LATE_REASON} characters. Rows for hours whose entry window has closed are late and need a reason; without one they are rejected, the rest are still imported. Rows that are not late ignore it.`}
          </p>
        </div>
        {!allowDemand && (
          <Alert kind="info">
            Demand entry is switched off on this server; demand cells must be blank.
          </Alert>
        )}
        {readError && <Alert kind="error">{readError}</Alert>}
        {report && report.problems.length > 0 && (
          <Alert
            kind="error"
            title={`${report.problems.length} problem(s) in ${fileName ?? "the file"}`}
          >
            <p>Nothing was imported. Fix the file and choose it again.</p>
            <ul className="mt-1 max-h-48 list-disc overflow-auto pl-5">
              {listed.map((p, i) => (
                <li key={`${p.line ?? "file"}:${i}`}>
                  {p.line === null ? "File" : `Line ${p.line}`}: {p.message}
                </li>
              ))}
            </ul>
            {hidden > 0 && <p className="mt-1">…and {hidden} more.</p>}
          </Alert>
        )}
        {report && report.problems.length === 0 && !saved && (
          <Alert kind={report.canImport ? "info" : "warning"} title="Preview">
            {report.canImport
              ? `${report.items.length} row(s) ready to import`
              : "The file has no rows with values."}
            {skippedNote}.
          </Alert>
        )}
        {importMutation.formError && (
          <Alert kind="error">
            {importMutation.formError}
            {importMutation.requestId ? ` (request ${importMutation.requestId})` : ""}
          </Alert>
        )}
        {saved && (
          <Alert kind={saved.rejected.length > 0 ? "warning" : "success"} title="Import result">
            <p>
              {saved.created} created, {saved.updated} updated, {saved.unchanged} unchanged,{" "}
              {saved.rejected.length} rejected.
            </p>
            {saved.rejected.length > 0 && (
              <ul className="mt-1 max-h-48 list-disc overflow-auto pl-5">
                {saved.rejected.slice(0, MAX_LISTED_PROBLEMS).map((r) => (
                  <li key={`${r.item.feeder_id}:${r.item.entry_date}:${itemPeriodLabel(r.item)}`}>
                    {feederName(r.item.feeder_id)}, {r.item.entry_date}{" "}
                    {itemPeriodLabel(r.item)}: {r.message}
                  </li>
                ))}
              </ul>
            )}
          </Alert>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={close}>{saved ? "Close" : "Cancel"}</Button>
          {!saved && (
            <Button
              disabled={!report?.canImport || busy || reasonBad}
              onClick={() => report && importMutation.mutate(report.items)}
            >
              {busy ? "Importing…" : "Import"}
            </Button>
          )}
        </div>
      </div>
    </Dialog>
  );
}
