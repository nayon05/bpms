import { useEffect, useState } from "react";
import type { TargetDefinition } from "../../api/types";
import { Field } from "../../components/forms/Field";
import { EnumSelect } from "../../components/forms/EnumSelect";
import { FormDialog } from "../../components/forms/FormDialog";
import { Button } from "../../components/ui/Button";
import { Input, Select, Textarea } from "../../components/ui/Input";
import { ENTRY_STATUSES, FEEDER_AGGREGATIONS, HOUR_CONVENTIONS, SOURCE_SEMANTICS } from "../../contract/generated";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { prettyEnum } from "../../lib/format";
import { EMPTY_TARGET_FORM, formFromTarget, parseTargetForm, toUpdateBody, withOfficialDemand, type TargetFormErrors, type TargetFormValues } from "../../lib/targets";
import { buildTargetSpec, describeSpec, MIXED_SOURCE_COLUMNS, TARGET_COLUMNS, type MeasureColumn } from "../../lib/targetSpec";

/** demand_mw is listed only when an old definition already uses it, disabled, so the form never hides what is stored. */
function ColumnOptions({ current }: { current: string }) {
  return (
    <>
      {TARGET_COLUMNS.map((c) => <option key={c} value={c}>{c}</option>)}
      {MIXED_SOURCE_COLUMNS.includes(current as MeasureColumn) && <option value={current} disabled>{current} (not allowed: mixes entered and derived demand)</option>}
    </>
  );
}

export type TargetFormMode = { kind: "create" } | { kind: "edit"; target: TargetDefinition } | { kind: "version"; from: TargetDefinition };

const TITLES = { create: "New target definition", edit: "Edit draft definition", version: "New version of this definition" } as const;

export function TargetFormDialog({ mode, onClose }: { mode: TargetFormMode | null; onClose: () => void }) {
  const api = useApi();
  const [values, setValues] = useState<TargetFormValues>(EMPTY_TARGET_FORM);
  const [errors, setErrors] = useState<TargetFormErrors>({});

  const save = useApiMutation({
    mutationFn: (body: Record<string, unknown>) => {
      if (mode?.kind === "edit") return api.forecasting.targets.update(mode.target.id, toUpdateBody(body as never) as never);
      return api.forecasting.targets.create(body);
    },
    invalidate: [["targets"]],
    successMessage: (t) => `Target definition ${t.name} v${t.version} was saved as a DRAFT. It is not usable for training until it is approved.`,
    onSuccess: onClose,
  });
  const { reset: resetMutation, clearError } = save;
  useEffect(() => {
    if (mode === null) return;
    setErrors({});
    resetMutation();
    clearError();
    setValues(mode.kind === "edit" ? formFromTarget(mode.target) : mode.kind === "version" ? formFromTarget(mode.from) : EMPTY_TARGET_FORM);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when the dialog is opened for a different subject
  }, [mode?.kind, mode && (mode.kind === "edit" ? mode.target.id : mode.kind === "version" ? mode.from.id : 0)]);

  const set = <K extends keyof TargetFormValues>(key: K, value: TargetFormValues[K]) => setValues((p) => ({ ...p, [key]: value }));
  const setTerm = (i: number, patch: Partial<{ column: MeasureColumn; coefficient: string }>) =>
    setValues((p) => ({ ...p, terms: p.terms.map((t, j) => (j === i ? { ...t, ...patch } : t)) }));
  const toggleStatus = (s: string) =>
    setValues((p) => ({ ...p, eligible_statuses: p.eligible_statuses.includes(s) ? p.eligible_statuses.filter((x) => x !== s) : [...p.eligible_statuses, s] }));

  const submit = () => {
    const parsed = parseTargetForm(values);
    if (!parsed.ok) { setErrors(parsed.errors); return; }
    setErrors({});
    save.mutate(parsed.value as unknown as Record<string, unknown>);
  };

  const nameFixed = mode?.kind === "edit" || mode?.kind === "version";
  const preview = buildTargetSpec(values.source_semantics, values.column, values.terms);
  const invalid = (k: keyof TargetFormErrors) => ({ "aria-invalid": errors[k] ? (true as const) : undefined, "aria-describedby": errors[k] ? `target-${k}-error` : undefined });

  return (
    <FormDialog
      open={mode !== null}
      title={mode ? TITLES[mode.kind] : TITLES.create}
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Save draft"
      pending={save.isPending}
      error={save.formError}
      requestId={save.requestId}
    >
      <p className="mb-3 text-sm text-slate-700">
        This describes what &quot;demand&quot; means for forecasting. Nothing here is assumed: choose each item as the business has defined it.
        A saved definition is a DRAFT and cannot be used for training until it is approved.
        {mode?.kind === "version" && " Approved definitions never change: saving creates the next version of the same name."}
      </p>
      {nameFixed ? (
        <p className="mb-3 text-sm"><span className="font-medium">Name:</span> {values.name}</p>
      ) : (
        <Field id="target-name" label="Name" error={errors.name} hint="Letters, digits, dot, dash and underscore. The version number is assigned automatically.">
          <Input id="target-name" value={values.name} onChange={(e) => set("name", e.target.value)} {...invalid("name")} />
        </Field>
      )}
      <Field id="target-description" label="Description" error={errors.description} hint="At least 10 characters: what is measured, by whom, and where the figure comes from.">
        <Textarea id="target-description" rows={3} value={values.description} onChange={(e) => set("description", e.target.value)} {...invalid("description")} />
      </Field>
      <div className="mb-3 flex flex-wrap items-center gap-2 rounded border border-slate-300 bg-slate-50 p-2 text-sm">
        <span>Official demand = local generation + received from grid + load shed + loss.</span>
        <Button variant="secondary" onClick={() => setValues(withOfficialDemand)}>Use the official demand formula</Button>
      </div>
      <Field id="target-source_semantics" label="How is demand obtained?" error={errors.source_semantics}>
        <EnumSelect id="target-source_semantics" value={values.source_semantics as never} options={SOURCE_SEMANTICS} placeholder="Choose…" onChange={(v) => set("source_semantics", v)} {...invalid("source_semantics")} />
      </Field>

      {(values.source_semantics === "MEASURED" || values.source_semantics === "OPERATOR_ENTERED") && (
        <Field id="target-column" label="Which recorded value is demand?" error={errors.spec}>
          <Select id="target-column" value={values.column} onChange={(e) => set("column", e.target.value)} {...invalid("spec")}>
            <option value="">Choose…</option>
            <ColumnOptions current={values.column} />
          </Select>
        </Field>
      )}
      {values.source_semantics === "DERIVED" && (
        <fieldset className="mb-3 rounded border border-slate-300 p-2">
          <legend className="px-1 text-sm font-medium">Terms (derived demand is a weighted sum of recorded values)</legend>
          {values.terms.map((t, i) => (
            <div key={i} className="mb-2 flex items-end gap-2">
              <div className="grow">
                <label htmlFor={`target-term-col-${i}`} className="mb-1 block text-xs">Value</label>
                <Select id={`target-term-col-${i}`} value={t.column} onChange={(e) => setTerm(i, { column: e.target.value as MeasureColumn })}>
                  <ColumnOptions current={t.column} />
                </Select>
              </div>
              <div className="w-28">
                <label htmlFor={`target-term-coef-${i}`} className="mb-1 block text-xs">Coefficient</label>
                <Input id={`target-term-coef-${i}`} inputMode="decimal" value={t.coefficient} onChange={(e) => setTerm(i, { coefficient: e.target.value })} />
              </div>
              <Button variant="ghost" aria-label={`Remove term ${i + 1}`} onClick={() => setValues((p) => ({ ...p, terms: p.terms.filter((_, j) => j !== i) }))}>Remove</Button>
            </div>
          ))}
          {values.terms.length < TARGET_COLUMNS.length && (
            <Button variant="secondary" onClick={() => setValues((p) => ({ ...p, terms: [...p.terms, { column: TARGET_COLUMNS.find((c) => !p.terms.some((t) => t.column === c)) ?? "received_from_grid_mw", coefficient: "" }] }))}>Add term</Button>
          )}
          {errors.spec && <p id="target-spec-error" role="alert" className="mt-1 text-xs text-red-700">{errors.spec}</p>}
        </fieldset>
      )}
      {preview.ok && <p className="mb-3 text-sm" aria-live="polite"><span className="font-medium">Resulting formula:</span> demand = {describeSpec(preview.spec)}</p>}

      <Field id="target-feeder_aggregation" label="How are feeder values combined into one PBS value?" error={errors.feeder_aggregation}
        hint="Choose according to what a feeder value represents (independent contributions, or figures that repeat a PBS-wide total). This is part of the business definition.">
        <EnumSelect id="target-feeder_aggregation" value={values.feeder_aggregation as never} options={FEEDER_AGGREGATIONS} placeholder="Choose…" onChange={(v) => set("feeder_aggregation", v)} {...invalid("feeder_aggregation")} />
      </Field>

      <fieldset className="mb-3" aria-describedby={errors.eligible_statuses ? "target-eligible_statuses-error" : undefined}>
        <legend className="mb-1 text-sm font-medium">Entry statuses whose values may be used</legend>
        <div className="flex flex-wrap gap-3">
          {ENTRY_STATUSES.map((s) => (
            <label key={s} className="flex items-center gap-1 text-sm">
              <input type="checkbox" checked={values.eligible_statuses.includes(s)} onChange={() => toggleStatus(s)} />
              {prettyEnum(s)}
            </label>
          ))}
        </div>
        {errors.eligible_statuses && <p id="target-eligible_statuses-error" role="alert" className="mt-1 text-xs text-red-700">{errors.eligible_statuses}</p>}
      </fieldset>

      <div className="grid grid-cols-2 gap-3">
        <Field id="target-timezone" label="Timezone" error={errors.timezone}>
          <Input id="target-timezone" value={values.timezone} onChange={(e) => set("timezone", e.target.value)} {...invalid("timezone")} />
        </Field>
        <Field id="target-hour_convention" label="Hour convention (optional now)" error={errors.hour_convention} hint="It must be chosen at approval at the latest.">
          <EnumSelect id="target-hour_convention" value={values.hour_convention as never} options={HOUR_CONVENTIONS} placeholder="Decide at approval" onChange={(v) => set("hour_convention", v)} {...invalid("hour_convention")} />
        </Field>
      </div>
    </FormDialog>
  );
}
