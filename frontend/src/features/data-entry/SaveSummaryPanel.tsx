import { Alert } from "../../components/feedback/Alert";
import type { SaveSummary } from "../../lib/entryGrid";

export interface SubmitSummary {
  submitted: number;
  skippedEmpty: number;
  alreadySubmitted: number;
  /** `label` names the row ("F1, 10:00"). */
  failed: { label: string; message: string }[];
}

export function SaveSummaryPanel<T>({ saved, submitted, itemLabel }: {
  saved: SaveSummary<T> | null; submitted: SubmitSummary | null;
  /** How a rejected item is named ("PBS A1, F1, 10:00"). */
  itemLabel: (item: T) => string;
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
              <p className="mt-1">Rejected values stay in the form so you can correct them. Entries that are no longer drafts are never overwritten.</p>
              <ul className="mt-1 list-disc pl-5">
                {saved.rejected.map((r, i) => <li key={i}>{itemLabel(r.item)}: {r.message}</li>)}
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
              {submitted.failed.map((f, i) => <li key={i}>{f.label}: {f.message}</li>)}
            </ul>
          )}
        </Alert>
      )}
    </div>
  );
}
