import type { SelectHTMLAttributes } from "react";
import { prettyEnum } from "../../lib/format";
import { Select } from "../ui/Input";

export interface EnumSelectProps<T extends string> extends Omit<SelectHTMLAttributes<HTMLSelectElement>, "value" | "onChange"> {
  value: T | "";
  options: readonly T[];
  onChange: (value: T | "") => void;
  placeholder?: string;
}

/** Select fed from a contract vocabulary (never a hand-typed list). */
export function EnumSelect<T extends string>({ value, options, onChange, placeholder, ...rest }: EnumSelectProps<T>) {
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value as T | "")} {...rest}>
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {options.map((o) => <option key={o} value={o}>{prettyEnum(o)}</option>)}
    </Select>
  );
}
