import { Alert } from "../../components/feedback/Alert";
import { formatHourLabel } from "../../lib/format";
import type { SaveSummary } from "../../lib/entryGrid";

export interface SubmitSummary {
  submitted: number;
  skippedEmpty: number;
  alreadySubmitted: number;
  failed: { feederId: number; hour: number; message: string }[];
}

export function SaveSummaryPanel({ saved, submitted, feederLabel, columnLabel = formatHourLabel }: {
  saved: SaveSummary | null; submitted: SubmitSummary | null; feederLabel: (id: number) => string;
  /** Label of a grid column (period); default HH:00. */
  columnLabel?: (col: number) => string;
}) {
  if (!saved && !submitted) return null;
  return (
    <div className="space-y-2" aria-live="polite">
      {saved && (
        <Alert kind={saved.rejected.length > 0 ? "warning" : "success"} title="Save result">
          <p>{saved.created} created, {saved.updated} updated, {saved.unchanged} unchanged, {saved.rejected.length} rejected.</p>
          {saved.late > 0 && <p className="mt-1">{saved.late} of the saved value(s) were entered late; the reason is recorded with them.</p>}
          {saved.rejected.length > 0 && (
            <>
              <p className="mt-1">Rejected values stay in the grid so you can correct them. Entries that are no longer drafts are never overwritten.</p>
              <ul className="mt-1 list-disc pl-5">
                {saved.rejected.map((r) => (
                  <li key={`${r.item.feeder_id}:${r.item.entry_hour}`}>{feederLabel(r.item.feeder_id)} at {columnLabel(r.item.entry_hour)}: {r.message}</li>
                ))}
              </ul>
            </>
          )}
        </Alert>
      )}
      {submitted && (
        <Alert kind={submitted.failed.length > 0 ? "warning" : "success"} title="Submit result">
          <p>
            {submitted.submitted} submitted for approval
            {submitted.skippedEmpty > 0 ? `, ${submitted.skippedEmpty} empty draft(s) skipped (enter a value first)` : ""}
            {submitted.alreadySubmitted > 0 ? `, ${submitted.alreadySubmitted} already past draft` : ""}.
          </p>
          {submitted.failed.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {submitted.failed.map((f) => <li key={`${f.feederId}:${f.hour}`}>{feederLabel(f.feederId)} at {columnLabel(f.hour)}: {f.message}</li>)}
            </ul>
          )}
        </Alert>
      )}
    </div>
  );
}
