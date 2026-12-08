import { checkRange } from "../../lib/dates";
import { Input } from "../ui/Input";
import { Field } from "./Field";

export interface DateRangeFieldsProps {
  idPrefix: string;
  from: string;
  to: string;
  maxDays: number;
  onChange: (range: { from: string; to: string }) => void;
}

/** Two date inputs that explain the server's range limit before the request is sent. */
export function DateRangeFields({ idPrefix, from, to, maxDays, onChange }: DateRangeFieldsProps) {
  const check = from && to ? checkRange(from, to, maxDays) : { ok: true as const };
  const error = check.ok ? undefined : check.error;
  return (
    <div className="flex flex-wrap gap-3">
      <Field id={`${idPrefix}-from`} label="From" error={error}>
        <Input id={`${idPrefix}-from`} type="date" value={from} aria-invalid={!!error} onChange={(e) => onChange({ from: e.target.value, to })} />
      </Field>
      <Field id={`${idPrefix}-to`} label="To" hint={`At most ${maxDays} days`}>
        <Input id={`${idPrefix}-to`} type="date" value={to} aria-invalid={!!error} onChange={(e) => onChange({ from, to: e.target.value })} />
      </Field>
    </div>
  );
}
