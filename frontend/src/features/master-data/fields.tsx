import type { FieldValues, Path, UseFormReturn } from "react-hook-form";
import { Field } from "../../components/forms/Field";
import { Input, Select, Textarea } from "../../components/ui/Input";

interface BaseProps<F extends FieldValues> {
  form: UseFormReturn<F>;
  name: Path<F>;
  label: string;
  hint?: string;
}

function errorOf<F extends FieldValues>(form: UseFormReturn<F>, name: Path<F>): string | undefined {
  return (form.formState.errors[name] as { message?: string } | undefined)?.message;
}

const describedBy = (name: string, error: string | undefined, hint: string | undefined) =>
  error ? `${name}-error` : hint ? `${name}-hint` : undefined;

export function TextField<F extends FieldValues>({ form, name, label, hint, type = "text", disabled }: BaseProps<F> & { type?: string; disabled?: boolean }) {
  const error = errorOf(form, name);
  return (
    <Field id={name} label={label} error={error} {...(hint ? { hint } : {})}>
      <Input id={name} type={type} disabled={disabled} aria-invalid={!!error} aria-describedby={describedBy(name, error, hint)} {...form.register(name)} />
    </Field>
  );
}

export function TextAreaField<F extends FieldValues>({ form, name, label, hint, rows = 4 }: BaseProps<F> & { rows?: number }) {
  const error = errorOf(form, name);
  return (
    <Field id={name} label={label} error={error} {...(hint ? { hint } : {})}>
      <Textarea id={name} rows={rows} aria-invalid={!!error} aria-describedby={describedBy(name, error, hint)} {...form.register(name)} />
    </Field>
  );
}

export interface Option { value: string; label: string }

export function SelectField<F extends FieldValues>({ form, name, label, hint, options, placeholder = "Select…", disabled }: BaseProps<F> & { options: readonly Option[]; placeholder?: string; disabled?: boolean }) {
  const error = errorOf(form, name);
  return (
    <Field id={name} label={label} error={error} {...(hint ? { hint } : {})}>
      <Select id={name} disabled={disabled} aria-invalid={!!error} aria-describedby={describedBy(name, error, hint)} {...form.register(name)}>
        <option value="">{placeholder}</option>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </Select>
    </Field>
  );
}

export function CheckboxField<F extends FieldValues>({ form, name, label }: Omit<BaseProps<F>, "hint">) {
  return (
    <div className="mb-3 flex items-center gap-2">
      <input id={name} type="checkbox" className="h-4 w-4" {...form.register(name)} />
      <label htmlFor={name} className="text-sm">{label}</label>
    </div>
  );
}

export const emptyToNull = (s: string): string | null => (s.trim() === "" ? null : s.trim());
