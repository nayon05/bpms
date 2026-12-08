import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { TargetDefinition } from "../../api/types";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { EnumSelect } from "../../components/forms/EnumSelect";
import { Field } from "../../components/forms/Field";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { HOUR_CONVENTIONS } from "../../contract/generated";
import { useApi } from "../../hooks/useApi";
import { useAllPbs } from "../../hooks/useLookups";
import { addDays, todayInTz } from "../../lib/dates";
import { formatDateTime } from "../../lib/format";
import { describeSpec } from "../../lib/targetSpec";
import { parseQualityForm, qualityBanner, qualityPbsView, type QualityFormErrors, type QualityQuery } from "../../lib/targets";

const POLICIES = [{ v: "drop", label: "Drop hours where some feeders did not report" }, { v: "keep", label: "Keep partially reported hours" }];

function QualityPanel({ query, target }: { query: QualityQuery; target: TargetDefinition | undefined }) {
  const api = useApi();
  const result = useQuery({ queryKey: ["quality", query], queryFn: () => api.forecasting.dataQuality({ ...query }) });
  return (
    <section aria-label={`Data quality for ${target ? `${target.name} v${target.version}` : `definition ${query.target_definition_id}`}`} className="space-y-2 rounded border border-slate-300 p-3">
      <h3 className="font-semibold">{target ? `${target.name} v${target.version}` : `Definition #${query.target_definition_id}`}</h3>
      {target && <p className="text-xs text-slate-600">Demand = {describeSpec(target.spec)}; feeders combined by {target.feeder_aggregation.toLowerCase()}.</p>}
      <QueryState query={result}>
        {(r) => {
          const banner = qualityBanner(r);
          const rows = r.pbs.map(qualityPbsView);
          return (
            <div className="space-y-2 text-sm">
              <Alert kind={banner.tone === "official" ? "success" : "warning"}>{banner.text}</Alert>
              <p className="text-xs text-slate-600">
                {r.rows} hourly rows from {r.entries_considered} entries, {r.date_from} to {r.date_to}; as of {formatDateTime(r.as_of)}; partial hours: {r.partial_policy}.
                Dataset hash <code>{r.dataset_hash.slice(0, 12)}</code>.
              </p>
              {rows.length === 0 && <Alert kind="warning">No data was found for this PBS and range.</Alert>}
              {rows.map((v, i) => (
                <div key={v.pbsId ?? i} className="space-y-1">
                  <table className="w-full border-collapse">
                    <caption className="sr-only">Quality summary</caption>
                    <tbody>
                      {[
                        ["Hourly slots", v.slots], ["Usable hours", v.usableHours], ["Completeness", v.completeness],
                        ...v.statusCounts.map((s) => [`Hours ${s.label.toLowerCase().replace("_", " ")}`, s.value] as const),
                        ["Longest gap", v.longestGap], ["Zero values", v.zeroValues], ["Negative values", v.negativeValues],
                        ["Flat runs of 24 h or more", v.flatRuns], ["Value range", v.valueRange], ["History span (days)", v.spanDays],
                      ].map(([label, value]) => (
                        <tr key={label} className="border-b border-slate-200"><th scope="row" className="py-1 pr-2 text-left font-normal text-slate-700">{label}</th><td className="py-1 text-right">{value}</td></tr>
                      ))}
                    </tbody>
                  </table>
                  {v.coverageChanges.length > 0 && <p>Feeder coverage changed on: {v.coverageChanges.join(", ")}. The series may not be comparable across these dates.</p>}
                  {v.historyNote && <p className={v.lessThanOneYear ? "font-medium" : ""}>{v.historyNote}</p>}
                </div>
              ))}
              {r.warnings.length > 0 && <ul className="list-disc pl-5 text-xs text-slate-700">{r.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
            </div>
          );
        }}
      </QueryState>
    </section>
  );
}

export function QualityExplorer() {
  const api = useApi();
  const pbs = useAllPbs();
  const targets = useQuery({ queryKey: ["targets", "all"], queryFn: () => api.forecasting.targets.list({ limit: 200 }) });
  const today = todayInTz();
  const [form, setForm] = useState({ a: "", b: "", pbs_id: "", date_from: addDays(today, -90), date_to: addDays(today, -1), hour_convention: "", partial_policy: "drop" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [submitted, setSubmitted] = useState<QualityQuery[]>([]);

  const byId = new Map((targets.data?.items ?? []).map((t) => [t.id, t]));
  const set = (k: keyof typeof form, v: string) => setForm((p) => ({ ...p, [k]: v }));

  const run = () => {
    const picks = [form.a, form.b].filter((x) => x !== "");
    const next: QualityQuery[] = [];
    const errs: Record<string, string> = {};
    if (picks.length === 0) errs["a"] = "Required";
    if (form.b !== "" && form.a === form.b) errs["b"] = "Choose a different definition to compare";
    picks.forEach((id, idx) => {
      const t = byId.get(Number(id));
      const parsed = parseQualityForm({ target_definition_id: id, pbs_id: form.pbs_id, date_from: form.date_from, date_to: form.date_to, hour_convention: form.hour_convention, partial_policy: form.partial_policy }, !!t?.hour_convention);
      if (parsed.ok) next.push(parsed.value);
      else for (const [k, m] of Object.entries(parsed.errors as QualityFormErrors)) errs[k === "target_definition_id" ? (idx === 0 ? "a" : "b") : k] = m ?? "";
    });
    setErrors(errs);
    if (Object.keys(errs).length === 0) setSubmitted(next);
  };

  const options = (targets.data?.items ?? []).map((t) => <option key={t.id} value={t.id}>{t.name} v{t.version} ({t.status})</option>);
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        Explore how complete and plausible the recorded data is under a definition, before approving it. Draft definitions can be explored; their
        results are labelled experimental. Choose a second definition to compare the two for the same PBS and dates.
      </p>
      {targets.isError && (
        <Alert kind="error" title="Target definitions could not be loaded">
          The selectors below are empty because the list failed to load.{" "}
          <button className="underline" onClick={() => void targets.refetch()}>Try again</button>
        </Alert>
      )}
      <div className="grid gap-x-3 sm:grid-cols-2">
        <Field id="dq-a" label="Definition" error={errors["a"]}>
          <Select id="dq-a" value={form.a} onChange={(e) => set("a", e.target.value)}><option value="">Choose…</option>{options}</Select>
        </Field>
        <Field id="dq-b" label="Compare with (optional)" error={errors["b"]}>
          <Select id="dq-b" value={form.b} onChange={(e) => set("b", e.target.value)}><option value="">No comparison</option>{options}</Select>
        </Field>
        <Field id="dq-pbs" label="PBS" error={errors["pbs_id"]} hint="One PBS per request keeps this query bounded.">
          <Select id="dq-pbs" value={form.pbs_id} onChange={(e) => set("pbs_id", e.target.value)}>
            <option value="">Choose…</option>
            {(pbs.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.code} {p.name}</option>)}
          </Select>
        </Field>
        <Field id="dq-policy" label="Partially reported hours" error={errors["partial_policy"]}>
          <Select id="dq-policy" value={form.partial_policy} onChange={(e) => set("partial_policy", e.target.value)}>
            {POLICIES.map((p) => <option key={p.v} value={p.v}>{p.label}</option>)}
          </Select>
        </Field>
        <Field id="dq-from" label="From" error={errors["date_from"]}><Input id="dq-from" type="date" value={form.date_from} onChange={(e) => set("date_from", e.target.value)} /></Field>
        <Field id="dq-to" label="To" error={errors["date_to"]}><Input id="dq-to" type="date" value={form.date_to} onChange={(e) => set("date_to", e.target.value)} /></Field>
        <Field id="dq-conv" label="Hour convention for exploration" error={errors["hour_convention"]} hint="Only used for definitions that have no hour convention recorded yet.">
          <EnumSelect id="dq-conv" value={form.hour_convention as never} options={HOUR_CONVENTIONS} placeholder="Not needed for approved definitions" onChange={(v) => set("hour_convention", v)} />
        </Field>
      </div>
      <Button onClick={run}>Show data quality</Button>
      {submitted.length > 0 && (
        <div className={submitted.length > 1 ? "grid gap-3 lg:grid-cols-2" : ""}>
          {submitted.map((q) => <QualityPanel key={JSON.stringify(q)} query={q} target={byId.get(q.target_definition_id)} />)}
        </div>
      )}
    </div>
  );
}
