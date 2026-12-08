import { useEffect, useState } from "react";
import { Alert } from "../feedback/Alert";
import { Field } from "../forms/Field";
import { Button } from "./Button";
import { Dialog } from "./Dialog";
import { Textarea } from "./Input";

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  /** Collect a reason (audited server-side for several actions); the confirm button stays disabled until it is long enough. */
  requireReason?: boolean;
  minReasonLength?: number;
  pending?: boolean;
  error?: string | null;
  onConfirm: (reason?: string) => void;
  onCancel: () => void;
}

export function ConfirmDialog({ open, title, message, confirmLabel = "Confirm", danger = false, requireReason = false, minReasonLength = 3, pending = false, error, onConfirm, onCancel }: ConfirmDialogProps) {
  const [reason, setReason] = useState("");
  useEffect(() => { if (open) setReason(""); }, [open]);
  const trimmed = reason.trim();
  const valid = !requireReason || trimmed.length >= minReasonLength;
  return (
    <Dialog open={open} title={title} onClose={onCancel}>
      <p className="mb-3 text-sm">{message}</p>
      {error && <div className="mb-3"><Alert kind="error">{error}</Alert></div>}
      {requireReason && (
        <Field id="confirm-reason" label="Reason" hint={`At least ${minReasonLength} characters. It is recorded in the audit trail.`}>
          <Textarea id="confirm-reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
      )}
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="secondary" onClick={onCancel} disabled={pending}>Cancel</Button>
        <Button variant={danger ? "danger" : "primary"} disabled={!valid || pending} onClick={() => onConfirm(requireReason ? trimmed : undefined)}>
          {pending ? "Working…" : confirmLabel}
        </Button>
      </div>
    </Dialog>
  );
}
