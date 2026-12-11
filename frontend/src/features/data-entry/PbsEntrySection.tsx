import { useQuery } from "@tanstack/react-query";
import type { EntrySummaryGrid, EntrySummaryPbs } from "../../api/types";
import { fetchAllPages } from "../../api/pagination";
import { Alert } from "../../components/feedback/Alert";
import { Skeleton } from "../../components/feedback/Skeleton";
import { Button } from "../../components/ui/Button";
import { useApi } from "../../hooks/useApi";
import { buildRows, countsLabels, feederPage, type EntryRow, type RowEdits, type StatusFilter } from "../../lib/entryRows";
import type { WritableField } from "../../lib/entryValidation";
import { EntryRowsTable } from "./EntryRowsTable";

/** A Grid section as the page shows it: only the feeders the filters keep, with the page and drawing decisions already made. */
export interface GridView {
  grid: EntrySummaryGrid;
  key: string;
  open: boolean;
  page: number;
  /** Open, but not drawn: it would pass the row limit. */
  held: boolean;
}

export interface PbsEntrySectionProps {
  pbs: EntrySummaryPbs;
  zoneName: string | null;
  grids: readonly GridView[];
  /** Shown with a header (REB view); a PBS user's single section has none. */
  withHeader: boolean;
  open: boolean;
  onToggle: () => void;
  onToggleGrid: (key: string) => void;
  onPage: (key: string, page: number) => void;
  date: string;
  edits: RowEdits;
  unsaved: number;
  status: StatusFilter;
  frozen: boolean;
  timezone: string;
  maxRows: number;
  perPage: number;
  draftCount: number;
  canSubmit: boolean;
  submitDisabled: boolean;
  onSubmit: () => void;
  onEdit: (row: EntryRow, field: WritableField, text: string) => void;
  onPaste: (rows: readonly EntryRow[], rowIndex: number, field: WritableField, text: string) => void;
}

const chevron = (open: boolean) => (
  <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" className={open ? "rotate-90" : ""}>
    <path d="M6 3l5 5-5 5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

function Chips({ labels }: { labels: readonly string[] }) {
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Counts">
      {labels.map((l) => <li key={l} className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-800">{l}</li>)}
    </ul>
  );
}

/** One PBS: its header (REB), and when open, its Grid sections. Entries are loaded only while the section is open. */
export function PbsEntrySection(props: PbsEntrySectionProps) {
  const { pbs, grids, open, date } = props;
  const api = useApi();
  const entries = useQuery({
    queryKey: ["entry-grid", "entries", pbs.pbs_id, date],
    enabled: open && !pbs.schedule_missing,
    queryFn: () => fetchAllPages((offset, limit) => api.entries.list({ pbs_id: pbs.pbs_id, date_from: date, date_to: date, offset, limit })),
  });
  const truncated = entries.data?.truncated === true;
  const headingId = `entry-pbs-${pbs.pbs_id}-title`;

  return (
    <section id={`entry-pbs-${pbs.pbs_id}`} aria-labelledby={props.withHeader ? headingId : undefined} className="space-y-3">
      {props.withHeader && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5">
          <h2 id={headingId} className="m-0 text-base">
            <button type="button" className="flex min-h-11 items-center gap-2 text-left" aria-expanded={open} onClick={props.onToggle}>
              {chevron(open)}<span className="font-bold">{pbs.pbs_code} – {pbs.pbs_name}</span>
              {props.zoneName && <span className="text-sm font-normal text-slate-600">{props.zoneName}</span>}
            </button>
          </h2>
          <div className="flex-1"><Chips labels={[...countsLabels(pbs.counts), ...(props.unsaved ? [`${props.unsaved} unsaved`] : [])]} /></div>
          {props.canSubmit && props.draftCount > 0 && (
            <Button variant="secondary" disabled={props.submitDisabled} onClick={props.onSubmit}>Submit drafts ({props.draftCount})</Button>
          )}
        </div>
      )}
      {open && (
        <div className={`space-y-4 ${props.withHeader ? "pl-4" : ""}`}>
          {pbs.schedule_missing && (
            <Alert kind="warning" title="No operational schedule">
              No operational schedule applies to {pbs.pbs_code} on {date}, so its periods are unknown and nothing can be entered. A Super Admin
              must assign one (Administration, Operational schedules).
            </Alert>
          )}
          {!pbs.schedule_missing && entries.isError && <Alert kind="error" title={`Could not load the entries of ${pbs.pbs_code}`}>{entries.error instanceof Error ? entries.error.message : "Unexpected error"}</Alert>}
          {truncated && <Alert kind="error" title="Not everything could be loaded">Too many entries for {pbs.pbs_code} on this day. Editing is disabled here to avoid acting on partial data.</Alert>}
          {!pbs.schedule_missing && pbs.periods.length === 0 && <Alert kind="info">No period of this PBS's schedule falls in the chosen hours.</Alert>}
          {grids.length === 0 && <Alert kind="info">No feeder of this PBS matches the filters on this date.</Alert>}
          {grids.map((g) => (
            <GridBlock key={g.key} view={g} section={props} loading={entries.isPending} entries={entries.data?.items} frozen={props.frozen || truncated} />
          ))}
        </div>
      )}
    </section>
  );
}

function GridBlock({ view, section, loading, entries, frozen }: {
  view: GridView; section: PbsEntrySectionProps; loading: boolean; entries: Parameters<typeof buildRows>[0]["entries"] | undefined; frozen: boolean;
}) {
  const { grid, open, key } = view;
  const page = feederPage(grid.feeders, view.page, section.perPage);
  const ready = open && !view.held && !section.pbs.schedule_missing && entries !== undefined;
  const rows = ready ? buildRows({ feeders: page.items, periods: section.pbs.periods, entries, edits: section.edits, filter: section.status }) : [];
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <h3 className="m-0 text-sm">
          <button type="button" className="flex min-h-11 items-center gap-2 text-left font-semibold" aria-expanded={open} onClick={() => section.onToggleGrid(key)}>
            {chevron(open)}{grid.grid_name}<span className="font-normal text-slate-600">({grid.grid_code})</span>
          </button>
        </h3>
        <Chips labels={countsLabels(grid.counts)} />
      </div>
      {open && view.held && (
        <Alert kind="warning" title="Not drawn">
          Showing this Grid would pass the limit of {section.maxRows} rows on screen. Collapse another section or narrow the filters (one hour, one PBS, one feeder or a status).
        </Alert>
      )}
      {open && !view.held && !section.pbs.schedule_missing && loading && <Skeleton blocks={1} height="h-16" />}
      {ready && rows.length === 0 && <p className="text-sm text-slate-600">No row of this Grid matches the status filter.</p>}
      {ready && rows.length > 0 && (
        <EntryRowsTable
          rows={rows} timezone={section.timezone} frozen={frozen}
          caption={`${section.pbs.pbs_code}, ${grid.grid_name}: values per feeder and period`}
          onEdit={section.onEdit}
          onPaste={(rowIndex, field, text) => section.onPaste(rows, rowIndex, field, text)}
        />
      )}
      {open && !view.held && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
          <span>{page.label}</span>
          {page.pages > 1 && (
            <>
              <Button variant="secondary" disabled={page.page === 0} onClick={() => section.onPage(key, page.page - 1)}>Previous feeders</Button>
              <Button variant="secondary" disabled={page.page >= page.pages - 1} onClick={() => section.onPage(key, page.page + 1)}>Next feeders</Button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
