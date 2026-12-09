import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { TouBand } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { Dialog } from "../../components/ui/Dialog";
import { Input, Select } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import {
  bandEndLabel, bandsBody, bandToRow, CATEGORIES, categoryLabel, DAY_TYPES, dayTypeLabel, describeProblem, MAX_BANDS, minuteToHhmm, rowCrossesMidnight,
  rowProblems, rowsCoverageProblems, sortBands, type Band, type BandRow, type DayType, type TouCategory,
} from "../../lib/tou";
import { TOU_KEYS, TOU_PREFIX } from "./touKeys";

interface Props { versionId: number; label: string; editable: boolean; onClose: () => void }

/** The bands of one TOU schedule version: editable while the version is a DRAFT, read-only afterwards (versions never change once active). */
export function TouBandsDialog({ versionId, label, editable, onClose }: Props) {
  const api = useApi();
  const q = useQuery({ queryKey: [...TOU_PREFIX, "version", versionId], queryFn: () => api.schedules.tou.version(versionId) });
  if (!editable) {
    return (
      <Dialog open wide title={`Bands of ${label}`} onClose={onClose}>
        <QueryState query={q} isEmpty={(v) => v.bands.length === 0} emptyMessage="This version has no bands.">
          {(v) => <BandTable bands={v.bands} caption={`Bands of ${label}`} />}
        </QueryState>
        <div className="mt-4 flex justify-end"><Button variant="secondary" onClick={onClose}>Close</Button></div>
      </Dialog>
    );
  }
  return (
    <QueryState query={q}>
      {(v) => <BandEditor versionId={versionId} label={label} initial={sortBands(v.bands as Band[]).map(bandToRow)} onClose={onClose} />}
    </QueryState>
  );
}

export function BandTable({ bands, caption }: { bands: readonly TouBand[]; caption: string }) {
  const columns = [
    col<TouBand>("Day type", (b) => dayTypeLabel(b.day_type)),
    col<TouBand>("Category", (b) => categoryLabel(b.category)),
    col<TouBand>("From", (b) => minuteToHhmm(b.start_minute)),
    col<TouBand>("To", (b) => bandEndLabel(b)),
  ];
  return <DataTable data={sortBands(bands as (TouBand & Band)[])} columns={columns} caption={caption} />;
}

function BandEditor({ versionId, label, initial, onClose }: { versionId: number; label: string; initial: BandRow[]; onClose: () => void }) {
  const api = useApi();
  const [rows, setRows] = useState<BandRow[]>(initial);
  const problems = rowProblems(rows);
  const coverage = rowsCoverageProblems(rows);
  const tooMany = rows.length > MAX_BANDS;
  const save = useApiMutation<BandRow[], unknown>({
    mutationFn: (r) => api.schedules.tou.replaceBands(versionId, bandsBody(r).bands),
    invalidate: TOU_KEYS, successMessage: "The bands were saved. The version is still a draft.", onSuccess: onClose,
  });
  const update = (i: number, patch: Partial<BandRow>) => setRows((rs) => rs.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const submit = () => { if (problems.size === 0 && !tooMany) save.mutate(rows); };

  return (
    <FormDialog open wide title={`Edit bands of ${label}`} onClose={onClose} onSubmit={submit} submitLabel="Save bands" pending={save.isPending} error={save.formError} requestId={save.requestId}>
      <p className="mb-3 text-sm text-slate-600">
        Times are Asia/Dhaka local time. A band whose end is at or before its start continues past midnight; 24:00 is the end of the day.
        Normal-day bands apply to every day that is not a holiday, weekends included. Holiday bands are optional: without them a holiday uses the normal-day bands.
        A draft may be saved incomplete; activation requires each day type to cover the 24 hours exactly once.
      </p>
      <table className="w-full text-sm">
        <caption className="sr-only">Bands being edited</caption>
        <thead>
          <tr className="text-left">
            <th scope="col" className="p-1">#</th><th scope="col" className="p-1">Day type</th><th scope="col" className="p-1">Category</th>
            <th scope="col" className="p-1">From (HH:MM)</th><th scope="col" className="p-1">To (HH:MM)</th><th scope="col" className="p-1"><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const problem = problems.get(i);
            const n = i + 1;
            return (
              <tr key={i} className="align-top">
                <td className="p-1">{n}</td>
                <td className="p-1">
                  <Select aria-label={`Band ${n} day type`} value={r.day_type} onChange={(e) => update(i, { day_type: e.target.value as DayType })}>
                    {DAY_TYPES.map((d) => <option key={d} value={d}>{dayTypeLabel(d)}</option>)}
                  </Select>
                </td>
                <td className="p-1">
                  <Select aria-label={`Band ${n} category`} value={r.category} onChange={(e) => update(i, { category: e.target.value as TouCategory })}>
                    {CATEGORIES.map((c) => <option key={c} value={c}>{categoryLabel(c)}</option>)}
                  </Select>
                </td>
                <td className="p-1">
                  <Input aria-label={`Band ${n} from`} value={r.start} placeholder="HH:MM" inputMode="numeric" aria-invalid={problem ? true : undefined}
                    aria-describedby={problem ? `band-${i}-problem` : undefined} onChange={(e) => update(i, { start: e.target.value })} />
                </td>
                <td className="p-1">
                  <Input aria-label={`Band ${n} to`} value={r.end} placeholder="HH:MM" inputMode="numeric" aria-invalid={problem ? true : undefined}
                    aria-describedby={problem ? `band-${i}-problem` : undefined} onChange={(e) => update(i, { end: e.target.value })} />
                  {rowCrossesMidnight(r) && <span className="text-xs text-slate-600">next day</span>}
                  {problem && <p id={`band-${i}-problem`} className="text-xs text-red-700">{problem}</p>}
                </td>
                <td className="p-1">
                  <Button variant="ghost" aria-label={`Remove band ${n}`} onClick={() => setRows((rs) => rs.filter((_, k) => k !== i))}>Remove</Button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="mt-2">
        <Button variant="secondary" disabled={rows.length >= MAX_BANDS}
          onClick={() => setRows((rs) => [...rs, { day_type: "NORMAL", category: "OFF_PEAK", start: rs.at(-1)?.end === "24:00" ? "00:00" : (rs.at(-1)?.end ?? "00:00"), end: "" }])}>
          Add band
        </Button>
        {tooMany && <p className="text-xs text-red-700">At most {MAX_BANDS} bands.</p>}
      </div>
      <div className="mt-3" aria-live="polite">
        {coverage.length === 0
          ? <Alert kind="success" title="Coverage check (this screen)">Each day type covers the 24 hours exactly once. The server checks again on activation.</Alert>
          : (
            <Alert kind="warning" title="Not ready for activation yet (you can still save the draft)">
              <ul className="list-disc pl-5">{coverage.map((p, k) => <li key={k}>{describeProblem(p)}</li>)}</ul>
            </Alert>
          )}
      </div>
      {problems.size > 0 && <p className="mt-2 text-sm text-red-700" role="alert">Correct the highlighted bands before saving.</p>}
    </FormDialog>
  );
}
