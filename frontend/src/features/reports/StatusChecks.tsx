import { ENTRY_STATUSES } from "../../contract/generated";
import { usePolicy } from "../../hooks/usePolicy";

/** Entry statuses to include. Nothing ticked = the central eligibility policy in force (D-02), named from /meta, unless the
 *  report says otherwise (`noneTicked`, e.g. Late entries counts every status). */
export function StatusChecks({ value, onChange, noneTicked }: { value: readonly string[]; onChange: (v: string[]) => void; noneTicked?: string }) {
  const policy = usePolicy();
  const defaults = policy.reportDefaultStatuses.length > 0 ? policy.reportDefaultStatuses.join(", ") : null;
  const toggle = (s: string) => onChange(value.includes(s) ? value.filter((x) => x !== s) : [...value, s]);
  return (
    <fieldset>
      <legend className="mb-1 text-sm font-medium">Entry statuses to include</legend>
      <div className="flex flex-wrap gap-3">
        {ENTRY_STATUSES.map((s) => (
          <label key={s} className="flex items-center gap-1 text-sm">
            <input type="checkbox" className="h-4 w-4" checked={value.includes(s)} onChange={() => toggle(s)} />
            {s}
          </label>
        ))}
      </div>
      <p className="mt-1 text-xs text-slate-600">{value.length === 0
        ? (noneTicked ?? `None ticked: the eligibility policy in force is used${defaults ? ` (${defaults})` : ""}.`)
        : "Only the ticked statuses are counted; the report notes that they differ from the policy if they do."}</p>
    </fieldset>
  );
}
