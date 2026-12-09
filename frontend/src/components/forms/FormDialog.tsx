import type { FormEvent, ReactNode } from "react";
import { Alert } from "../feedback/Alert";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";

export interface FormDialogProps {
  open: boolean;
  title: string;
  onClose: () => void;
  onSubmit: (e: FormEvent<HTMLFormElement>) => void;
  submitLabel?: string;
  pending?: boolean;
  error?: string | null;
  requestId?: string | null;
  children: ReactNode;
  /** A wider dialog for table-like forms. */
  wide?: boolean;
}

export function FormDialog({ open, title, onClose, onSubmit, submitLabel = "Save", pending = false, error, requestId, children, wide = false }: FormDialogProps) {
  return (
    <Dialog open={open} title={title} onClose={onClose} wide={wide}>
      <form onSubmit={(e) => { e.preventDefault(); onSubmit(e); }} noValidate>
        {error && (
          <div className="mb-3">
            <Alert kind="error">
              <p>{error}</p>
              {requestId && <p className="text-xs">Reference: {requestId}</p>}
            </Alert>
          </div>
        )}
        {children}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose} disabled={pending}>Cancel</Button>
          <Button type="submit" disabled={pending}>{pending ? "Saving…" : submitLabel}</Button>
        </div>
      </form>
    </Dialog>
  );
}
