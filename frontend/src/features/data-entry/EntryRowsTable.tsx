import { useRef, type ClipboardEvent, type KeyboardEvent } from "react";
import { Badge, statusTone } from "../../components/ui/Badge";
import { MEASURE_COLUMN_LABEL, ROW_STATUS_LABEL, type EntryRow } from "../../lib/entryRows";
import { WRITABLE_FIELDS, type WritableField } from "../../lib/entryValidation";
import { opensAtLabel, periodRangeLabel } from "../../lib/operationalTime";

export interface EntryRowsTableProps {
  rows: readonly EntryRow[];
  caption: string;
  timezone: string;
  /** Nothing is editable (future date, partial data). */
  frozen: boolean;
  onEdit: (row: EntryRow, field: WritableField, text: string) => void;
  onPaste: (rowIndex: number, field: WritableField, text: string) => void;
}

/** One Grid section (or one page of it): a row per feeder x period, the four measures as columns, demand read-only.
 *  Arrow Up/Down and Enter move between rows in the same column; Esc restores the saved value; a spreadsheet block pastes
 *  across the measures and down the rows. */
export function EntryRowsTable({ rows, caption, timezone, frozen, onEdit, onPaste }: EntryRowsTableProps) {
  const inputs = useRef(new Map<string, HTMLInputElement>());
  const at = (r: number, f: number) => `${r}:${f}`;

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>, r: number, f: number, row: EntryRow, field: WritableField) {
    if (e.key === "Escape") { onEdit(row, field, row.base[field]); return; }
    const step = e.key === "ArrowDown" || e.key === "Enter" ? 1 : e.key === "ArrowUp" ? -1 : 0;
    if (step === 0) return;
    const next = inputs.current.get(at(r + step, f));
    if (!next) return;
    e.preventDefault();
    next.focus();
  }

  function handlePaste(e: ClipboardEvent<HTMLInputElement>, r: number, field: WritableField) {
    const text = e.clipboardData.getData("text");
    if (!/[\t\n]/.test(text.trim())) return;                 // a single value pastes normally
    e.preventDefault();
    onPaste(r, field, text);
  }

  return (
    <div className="overflow-x-auto rounded border border-slate-200 bg-white">
      <table className="w-full min-w-[56rem] border-collapse text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="bg-slate-100 text-left text-xs text-slate-700">
            <th scope="col" className="px-2 py-2">Feeder</th>
            <th scope="col" className="px-2 py-2">Period</th>
            <th scope="col" className="px-2 py-2">Status</th>
            {WRITABLE_FIELDS.map((f) => <th key={f} scope="col" className="px-2 py-2 text-right">{MEASURE_COLUMN_LABEL[f]} (MW)</th>)}
            <th scope="col" className="px-2 py-2 text-right">Demand (MW, calculated)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, r) => {
            const editable = row.editable && !frozen;
            const range = periodRangeLabel(row.period.start_at, row.period.end_at, timezone) || row.period.label;
            const tone = row.changed ? "bg-blue-50" : editable ? "" : "bg-slate-50";
            return (
              <tr key={row.key} className={`border-t border-slate-200 ${tone}`}>
                <th scope="row" className="px-2 py-1 text-left font-semibold">{row.firstOfFeeder ? row.feederCode : <span className="sr-only">{row.feederCode}</span>}</th>
                <td className="whitespace-nowrap px-2 py-1 tabular-nums">
                  {range}
                  {row.late && editable && <span className="ml-2"><Badge tone="warn">Late</Badge></span>}
                  {row.status === "NOT_OPEN" && <span className="ml-2 text-xs text-slate-600">Opens {opensAtLabel(row.period.end_at, timezone)}</span>}
                </td>
                <td className="px-2 py-1"><Badge tone={statusTone(row.status)}>{ROW_STATUS_LABEL[row.status]}</Badge></td>
                {WRITABLE_FIELDS.map((field, f) => {
                  const error = row.errors[field];
                  const border = error ? "border-red-600 bg-red-50" : "border-slate-400";
                  return (
                    <td key={field} className="px-1 py-1">
                      <input
                        ref={(el) => { if (el) inputs.current.set(at(r, f), el); else inputs.current.delete(at(r, f)); }}
                        className={`w-full rounded border px-2 py-1 text-right tabular-nums read-only:border-slate-200 read-only:bg-slate-100 read-only:text-slate-600 ${border}`}
                        inputMode="decimal"
                        autoComplete="off"
                        value={row.values[field]}
                        placeholder={field === "loss_mw" && row.entryId === null && editable ? "0" : undefined}
                        readOnly={!editable}
                        aria-readonly={!editable}
                        aria-invalid={!!error}
                        aria-label={`${row.feederCode}, ${row.period.label}, ${MEASURE_COLUMN_LABEL[field]}, ${ROW_STATUS_LABEL[row.status].toLowerCase()}${row.late && editable ? ", late" : ""}${error ? `, error: ${error}` : ""}`}
                        title={error ?? undefined}
                        onChange={(e) => onEdit(row, field, e.target.value)}
                        onKeyDown={(e) => onKeyDown(e, r, f, row, field)}
                        onPaste={(e) => handlePaste(e, r, field)}
                      />
                    </td>
                  );
                })}
                <td className="px-2 py-1 text-right font-semibold tabular-nums" aria-label={`${row.feederCode}, ${row.period.label}, demand`}>
                  {row.demand ?? <span className="font-normal text-slate-500" title="A value is missing or not valid">—</span>}
                  {row.demandEntered && <span className="ml-1 text-xs font-normal italic text-slate-600">entered</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
