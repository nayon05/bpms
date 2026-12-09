import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { TouHoliday, TouHolidayRevision } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input, Select, Textarea } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { todayInTz } from "../../lib/dates";
import { formatDate, formatDateTime } from "../../lib/format";
import { DEFAULT_LIMIT } from "../../lib/paging";
import { holidayBody, holidayProblems, isRetroactive, type HolidayInput } from "../../lib/tou";
import { TOU_KEYS, TOU_PREFIX } from "./touKeys";

/** The ONE national holiday calendar (U-9 / B5): additions and revocations only, every change logged; a past or today's date needs a reason. */
export function TouHolidaysTab({ canManage }: { canManage: boolean }) {
  const api = useApi();
  const thisYear = Number(todayInTz().slice(0, 4));
  const [year, setYear] = useState(String(thisYear));
  const [includeRevoked, setIncludeRevoked] = useState(false);
  const [offset, setOffset] = useState(0);
  const [revOffset, setRevOffset] = useState(0);
  const [adding, setAdding] = useState(false);
  const [revoking, setRevoking] = useState<TouHoliday | null>(null);

  const holidays = useQuery({
    queryKey: [...TOU_PREFIX, "holidays", year, includeRevoked, offset],
    queryFn: () => api.schedules.tou.holidays.list({ year: year || null, include_revoked: includeRevoked, limit: DEFAULT_LIMIT, offset }),
    placeholderData: keepPreviousData,
  });
  const revisions = useQuery({
    queryKey: [...TOU_PREFIX, "holiday-revisions", revOffset],
    queryFn: () => api.schedules.tou.holidays.revisions({ limit: DEFAULT_LIMIT, offset: revOffset }),
    placeholderData: keepPreviousData,
  });
  const revoke = useApiMutation<{ id: number; reason: string }, unknown>({
    mutationFn: ({ id, reason }) => api.schedules.tou.holidays.revoke(id, reason), invalidate: TOU_KEYS,
    successMessage: "The holiday was revoked. The change is kept in the calendar log.", onSuccess: () => setRevoking(null),
  });

  const columns = [
    col<TouHoliday>("Date", (h) => formatDate(h.holiday_date)),
    col<TouHoliday>("Name", (h) => h.name),
    col<TouHoliday>("Status", (h) => (h.revoked_at ? <Badge tone="bad">Revoked</Badge> : <Badge tone="good">In force</Badge>)),
    col<TouHoliday>("Added", (h) => `${formatDateTime(h.added_at)}${h.add_reason ? ` – ${h.add_reason}` : ""}`),
    col<TouHoliday>("Revoked", (h) => (h.revoked_at ? `${formatDateTime(h.revoked_at)}${h.revoke_reason ? ` – ${h.revoke_reason}` : ""}` : "")),
    ...(canManage ? [col<TouHoliday>("Actions", (h) => (h.revoked_at ? null : (
      <Button variant="ghost" aria-label={`Revoke ${h.name} (${h.holiday_date})`} onClick={() => { revoke.clearError(); setRevoking(h); }}>Revoke</Button>
    )))] : []),
  ];
  const revColumns = [
    col<TouHolidayRevision>("Revision", (r) => r.revision_no),
    col<TouHolidayRevision>("Change", (r) => (r.action === "ADD" ? "Added" : r.action === "REVOKE" ? "Revoked" : r.action)),
    col<TouHolidayRevision>("Holiday date", (r) => formatDate(r.holiday_date)),
    col<TouHolidayRevision>("Retroactive", (r) => (r.retroactive ? <Badge tone="warn">Yes</Badge> : "No")),
    col<TouHolidayRevision>("When", (r) => formatDateTime(r.changed_at)),
    col<TouHolidayRevision>("Reason", (r) => r.reason ?? ""),
  ];
  const today = todayInTz();
  const years = Array.from({ length: 5 }, (_, i) => String(thisYear + 1 - i));

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-slate-600">
        There is one national holiday calendar, used for TOU classification and forecasting. A holiday is never edited or deleted: it is added, and revoked if
        wrong, and every change is logged. Adding or revoking a holiday for today or an earlier date changes how past periods are classified, so it needs a reason.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-40">
          <Field id="h-year" label="Year">
            <Select id="h-year" value={year} onChange={(e) => { setYear(e.target.value); setOffset(0); }}>
              <option value="">All years</option>
              {years.map((y) => <option key={y} value={y}>{y}</option>)}
            </Select>
          </Field>
        </div>
        <label className="mb-3 flex items-center gap-2 text-sm">
          <input type="checkbox" className="h-4 w-4" checked={includeRevoked} onChange={(e) => { setIncludeRevoked(e.target.checked); setOffset(0); }} />
          Show revoked holidays
        </label>
        {canManage && <div className="mb-3 ml-auto"><Button onClick={() => setAdding(true)}>Add holiday</Button></div>}
      </div>
      <QueryState query={holidays} isEmpty={(p) => p.total === 0} emptyMessage="No holidays are registered for this selection.">
        {(p) => (
          <>
            <DataTable data={p.items} columns={columns} caption="National holidays" />
            <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
          </>
        )}
      </QueryState>

      <section aria-labelledby="h-log" className="space-y-2">
        <h3 id="h-log" className="font-medium">Calendar change log (newest first)</h3>
        <QueryState query={revisions} isEmpty={(p) => p.total === 0} emptyMessage="The calendar has not been changed yet.">
          {(p) => (
            <>
              <DataTable data={p.items} columns={revColumns} caption="Holiday calendar change log" />
              <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setRevOffset} />
            </>
          )}
        </QueryState>
      </section>

      {adding && <AddHolidayDialog today={today} onClose={() => setAdding(false)} />}
      <ConfirmDialog
        open={revoking !== null} title="Revoke holiday" danger confirmLabel="Revoke" requireReason
        message={revoking ? `${revoking.name} (${formatDate(revoking.holiday_date)}) will no longer count as a holiday.${isRetroactive(revoking.holiday_date, today) ? " This date is today or in the past, so periods already classified with it change." : ""}` : ""}
        pending={revoke.isPending} error={revoke.formError} onCancel={() => setRevoking(null)}
        onConfirm={(reason) => revoking && reason && revoke.mutate({ id: revoking.id, reason })}
      />
    </div>
  );
}

function AddHolidayDialog({ today, onClose }: { today: string; onClose: () => void }) {
  const api = useApi();
  const [input, setInput] = useState<HolidayInput>({ holiday_date: "", name: "", reason: "" });
  const [touched, setTouched] = useState(false);
  const problems = holidayProblems(input, today);
  const valid = !problems.holiday_date && !problems.name && !problems.reason;
  const save = useApiMutation<HolidayInput, TouHoliday>({
    mutationFn: (v) => api.schedules.tou.holidays.add(holidayBody(v)), invalidate: TOU_KEYS, successMessage: "The holiday was added.", onSuccess: onClose,
  });
  const show = (p: string | null) => (touched && p ? p : undefined);
  const retro = /^\d{4}-\d{2}-\d{2}$/.test(input.holiday_date) && isRetroactive(input.holiday_date, today);
  return (
    <FormDialog open title="Add holiday" onClose={onClose} pending={save.isPending} error={save.formError} requestId={save.requestId}
      onSubmit={() => { setTouched(true); if (valid) save.mutate(input); }}>
      <Field id="h-date" label="Date" error={show(problems.holiday_date)}>
        <Input id="h-date" type="date" value={input.holiday_date} aria-invalid={!!show(problems.holiday_date)} onChange={(e) => setInput({ ...input, holiday_date: e.target.value })} />
      </Field>
      <Field id="h-name" label="Name" error={show(problems.name)}>
        <Input id="h-name" value={input.name} aria-invalid={!!show(problems.name)} onChange={(e) => setInput({ ...input, name: e.target.value })} />
      </Field>
      <Field id="h-reason" label={retro ? "Reason (required: this date is today or in the past)" : "Reason (optional)"} error={show(problems.reason)}
        hint="Recorded in the calendar log and the audit trail.">
        <Textarea id="h-reason" rows={2} value={input.reason} aria-invalid={!!show(problems.reason)} onChange={(e) => setInput({ ...input, reason: e.target.value })} />
      </Field>
    </FormDialog>
  );
}
