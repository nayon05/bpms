import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { HolidayCoverageOverview, HolidayCoverageVersion } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { Button } from "../../components/ui/Button";
import { Input, Textarea } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { formatDateTime } from "../../lib/format";
import { canManageHolidayCoverage, coverageBody, coverageLabel, coverageProblems, coverageValid, type CoverageForm } from "../../lib/holidayCoverage";

const EMPTY: CoverageForm = { from: "", to: "", withdraw: false, reason: "" };

/**
 * D-07: new forecasting models use the central holiday calendar (one "is the target day a holiday" flag). Only dates inside the
 * declared coverage are trusted; outside it training and holiday-aware forecasts are refused, never guessed. Shown to holders of
 * schedules:read; only a Super Admin changes it.
 */
export function HolidayCoverageCard() {
  const api = useApi();
  const overview = useQuery({ queryKey: ["holiday-coverage"], queryFn: () => api.holidayCoverage.overview() });
  return (
    <section aria-labelledby="holiday-coverage-h" className="space-y-2">
      <h2 id="holiday-coverage-h" className="font-medium">Holiday calendar for forecasting</h2>
      <QueryState query={overview}>{(o) => <Body overview={o} />}</QueryState>
    </section>
  );
}

function Body({ overview }: { overview: HolidayCoverageOverview }) {
  const api = useApi();
  const actor = useCurrentUser();
  const manage = canManageHolidayCoverage(actor);
  const [form, setForm] = useState<CoverageForm>(EMPTY);
  const [touched, setTouched] = useState(false);
  const problems = coverageProblems(form, overview.current);
  const save = useApiMutation<void, unknown>({
    mutationFn: () => api.holidayCoverage.change(coverageBody(form)),
    invalidate: [["holiday-coverage"]], successMessage: "Saved; it applies to the next training run and forecast.",
    onSuccess: () => { setForm(EMPTY); setTouched(false); },
  });
  const show = (p: string | null) => (touched ? p ?? undefined : undefined);
  const columns = [
    col<HolidayCoverageVersion>("Version", (v) => `${v.version_no}${v.current ? " (in force)" : ""}`),
    col<HolidayCoverageVersion>("Covered", (v) => coverageLabel(v)),
    col<HolidayCoverageVersion>("Since", (v) => formatDateTime(v.effective_from)),
    col<HolidayCoverageVersion>("Reason", (v) => v.reason),
    col<HolidayCoverageVersion>("By", (v) => (v.created_by === null ? "" : `user #${v.created_by}`)),
  ];
  const declared = overview.current !== null && overview.current.covered_from !== null;
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-700">
        New models get one feature from the national holiday calendar: whether the target day is a holiday. A day outside the declared
        coverage is unknown, not a normal day, so training and holiday-aware forecasts that need it are refused. Models trained before
        this feature keep working unchanged.
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-slate-600">Declared complete</dt><dd>{coverageLabel(overview.current)}</dd>
        <dt className="text-slate-600">Calendar revision</dt><dd>{overview.calendar_revision}</dd>
        <dt className="text-slate-600">Holidays inside it</dt><dd>{overview.holidays_in_coverage}</dd>
      </dl>
      {!declared && (
        <Alert kind="warning">No coverage is declared: new training runs will fail until a Super Admin completes the calendar and declares the dates it covers.</Alert>
      )}
      {manage && (
        <div className="space-y-2">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" className="h-4 w-4" checked={form.withdraw} onChange={(e) => setForm({ ...form, withdraw: e.target.checked })} />
            Withdraw the declaration (nothing covered)
          </label>
          {!form.withdraw && (
            <div className="flex flex-wrap gap-3">
              <Field id="hc-from" label="First covered date" error={show(problems.from)}>
                <Input id="hc-from" type="date" value={form.from} onChange={(e) => setForm({ ...form, from: e.target.value })} />
              </Field>
              <Field id="hc-to" label="Last covered date (inclusive)" error={show(problems.to)}>
                <Input id="hc-to" type="date" value={form.to} onChange={(e) => setForm({ ...form, to: e.target.value })} />
              </Field>
            </div>
          )}
          {form.withdraw && show(problems.from) && <p role="alert" className="text-sm text-red-700">{problems.from}</p>}
          <Field id="hc-reason" label="Reason" error={show(problems.reason)} hint="Recorded in the audit trail; name the official source.">
            <Textarea id="hc-reason" rows={2} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} />
          </Field>
          {save.formError && <p role="alert" className="text-sm text-red-700">{save.formError}</p>}
          <Button disabled={save.isPending} onClick={() => { setTouched(true); if (coverageValid(problems)) save.mutate(); }}>
            Save new coverage version
          </Button>
        </div>
      )}
      {overview.versions.length > 0
        ? <DataTable data={overview.versions} columns={columns} caption="Holiday coverage history" />
        : <p className="text-sm text-slate-600">No coverage has ever been declared.</p>}
    </div>
  );
}
