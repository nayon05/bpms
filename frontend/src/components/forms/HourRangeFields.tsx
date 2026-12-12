import { HOUR_OPTIONS } from "../../lib/entryRows";
import { Select } from "../ui/Input";
import { Field } from "./Field";

export interface HourRange { from: number | null; to: number | null }

export interface HourRangeFieldsProps {
  idPrefix: string;
  value: HourRange;
  onChange: (range: HourRange) => void;
}

/** "Hour" and "Up to hour" (Asia/Dhaka clock hours of a period's start). Whole day = both null; choosing an hour selects that
 *  one hour (both bounds); "Up to hour" widens it; an end before the start wraps past midnight, as the server reads it.
 *  Returns two fields without a wrapper, so each page places them in its own filter layout. */
export function HourRangeFields({ idPrefix, value, onChange }: HourRangeFieldsProps) {
  const str = (h: number | null) => (h === null ? "" : String(h));
  return (
    <>
      <Field id={`${idPrefix}-hour-from`} label="Hour">
        <Select id={`${idPrefix}-hour-from`} value={str(value.from)}
          onChange={(e) => { const v = e.target.value === "" ? null : Number(e.target.value); onChange({ from: v, to: v }); }}>
          <option value="">Whole day</option>
          {HOUR_OPTIONS.map((h) => <option key={h.value} value={h.value}>{h.label}</option>)}
        </Select>
      </Field>
      <Field id={`${idPrefix}-hour-to`} label="Up to hour">
        <Select id={`${idPrefix}-hour-to`} value={str(value.to)} disabled={value.from === null}
          onChange={(e) => onChange({ from: value.from, to: Number(e.target.value) })}>
          {value.from === null && <option value="">Whole day</option>}
          {HOUR_OPTIONS.map((h) => <option key={h.value} value={h.value}>{h.label}</option>)}
        </Select>
      </Field>
    </>
  );
}
