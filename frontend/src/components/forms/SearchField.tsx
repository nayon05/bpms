import { Button } from "../ui/Button";
import { Input } from "../ui/Input";
import { Field } from "./Field";

/**
 * A labelled search box for list screens. The caller owns the text (and debounces it before querying the server); Escape or
 * the Clear button empties it. Clear appears only when there is something to clear.
 */
export function SearchField({ id, label, value, onChange, placeholder, hint }: {
  id: string; label: string; value: string; onChange: (value: string) => void; placeholder?: string; hint?: string;
}) {
  return (
    <div className="w-full max-w-sm">
      <Field id={id} label={label} {...(hint ? { hint } : {})}>
        <div className="flex items-center gap-1">
          <Input
            id={id} type="search" value={value} autoComplete="off" spellCheck={false} placeholder={placeholder}
            aria-describedby={hint ? `${id}-hint` : undefined}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Escape" && value !== "") { e.preventDefault(); onChange(""); } }}
          />
          {value !== "" && <Button variant="ghost" aria-label={`Clear: ${label}`} onClick={() => onChange("")}>Clear</Button>}
        </div>
      </Field>
    </div>
  );
}
