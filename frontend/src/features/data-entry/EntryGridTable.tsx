import { useRef, type ClipboardEvent, type KeyboardEvent } from "react";
import { formatHourLabel } from "../../lib/format";
import {
  cellId, editKey, isCellEditable, moveCell, valueAt, type Edits, type GridModel,
} from "../../lib/entryGrid";
import type { MeasureField } from "../../lib/entryValidation";

export interface EntryGridTableProps {
  model: GridModel;
  edits: Edits;
  field: MeasureField;
  measureLabel: string;
  feederLabel: (feederId: number) => string;
  /** True for future dates: nothing is editable. */
  frozen: boolean;
  errors: ReadonlyMap<string, string>;
  onEdit: (feederId: number, hour: number, text: string) => void;
  onRevert: (feederId: number, hour: number) => void;
  onPaste: (rowIndex: number, hour: number, text: string) => void;
  /**
   * Time-based state of an hour from the server's schedule: `closed` is a reason the hour cannot be entered yet (its period has not
   * ended), `late` means its entry window has closed so a value entered now needs a reason. Omitted = no time information.
   */
  hourInfo?: (hour: number) => { closed: string | null; late: boolean };
  /** Column heading (the server's period label, e.g. "06:30", or "24:00" for an hour-ending day); default HH:00 of the column. */
  columnLabel?: (col: number) => string;
}

/** Feeders x periods. Arrow keys/Enter move, Esc reverts a cell, spreadsheet paste fills across and down. */
export function EntryGridTable({ model, edits, field, measureLabel, feederLabel, frozen, errors, onEdit, onRevert, onPaste, hourInfo, columnLabel = formatHourLabel }: EntryGridTableProps) {
  const inputs = useRef(new Map<string, HTMLInputElement>());
  const hours = Array.from({ length: model.columns }, (_, h) => h);

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>, row: number, col: number, feederId: number) {
    if (e.key === "Escape") { onRevert(feederId, col); return; }
    const next = moveCell({ row, col }, e.key, model.rows.length, model.columns);
    if (!next) return;
    e.preventDefault();
    inputs.current.get(`${next.row}:${next.col}`)?.focus();
  }

  function handlePaste(e: ClipboardEvent<HTMLInputElement>, row: number, col: number) {
    const text = e.clipboardData.getData("text");
    if (!/[\t\n]/.test(text.trim())) return;          // a single value pastes normally
    e.preventDefault();
    onPaste(row, col, text);
  }

  return (
    <div className="overflow-x-auto rounded border border-slate-200 bg-white">
      <table className="border-collapse text-xs">
        <caption className="sr-only">{`${measureLabel} per feeder and period`}</caption>
        <thead>
          <tr className="bg-slate-100">
            <th scope="col" className="sticky left-0 z-10 min-w-40 bg-slate-100 px-2 py-1 text-left">Feeder</th>
            {hours.map((h) => {
              const info = hourInfo?.(h);
              return (
                <th key={h} scope="col" className={`px-1 py-1 font-medium ${info?.late ? "text-amber-800" : info?.closed ? "text-slate-500" : ""}`}
                  title={info?.closed ?? (info?.late ? "Late: a reason is needed to enter this period" : undefined)}>
                  {columnLabel(h)}
                  {info?.late ? <span className="sr-only">, late: a reason is needed</span> : null}
                  {info?.closed ? <span className="sr-only">, not open yet</span> : null}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {model.rows.map((row, r) => (
            <tr key={row.feederId} className="border-t border-slate-200">
              <th scope="row" className="sticky left-0 z-10 bg-white px-2 py-1 text-left font-medium">{feederLabel(row.feederId)}</th>
              {hours.map((h) => {
                const meta = model.meta.get(cellId(row.feederId, h));
                const info = hourInfo?.(h);
                const closed = info?.closed ?? null;
                const editable = !frozen && closed === null && isCellEditable(model.meta, row.feederId, h);
                const key = editKey(row.feederId, h, field);
                const error = errors.get(key);
                const dirty = edits[key] !== undefined;
                // DEM-1: a historical demand typed by an operator is marked "entered"; other demand is calculated by the server.
                const entered = field === "demand_mw" && meta?.demandEntered === true;
                const tone = error ? "border-red-600 bg-red-50" : dirty ? "border-amber-400 bg-amber-50" : editable ? "border-slate-200" : "border-slate-200 bg-slate-100 text-slate-600";
                return (
                  <td key={h} className="p-0.5">
                    <input
                      ref={(el) => { if (el) inputs.current.set(`${r}:${h}`, el); else inputs.current.delete(`${r}:${h}`); }}
                      className={`w-16 rounded border px-1 py-1 text-right ${tone}${entered ? " italic" : ""}`}
                      inputMode="decimal"
                      autoComplete="off"
                      value={valueAt(model.rows, edits, row.feederId, h, field)}
                      readOnly={!editable}
                      aria-readonly={!editable}
                      aria-invalid={!!error}
                      aria-label={`${feederLabel(row.feederId)}, ${columnLabel(h)}, ${measureLabel}${meta ? `, ${meta.status.toLowerCase()}` : ""}${entered ? ", entered (historical)" : ""}${error ? `, error: ${error}` : ""}`}
                      title={error ?? closed ?? (info?.late && editable ? "Late: a reason is needed" : meta ? `Status: ${meta.status}${entered ? "; demand entered by an operator (historical)" : ""}` : undefined)}
                      onChange={(e) => onEdit(row.feederId, h, e.target.value)}
                      onKeyDown={(e) => onKeyDown(e, r, h, row.feederId)}
                      onPaste={(e) => handlePaste(e, r, h)}
                    />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
