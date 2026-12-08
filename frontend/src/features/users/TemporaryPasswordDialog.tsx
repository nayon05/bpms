import { useState } from "react";
import { Alert } from "../../components/feedback/Alert";
import { Button } from "../../components/ui/Button";
import { Dialog } from "../../components/ui/Dialog";

export interface RevealedPassword { email: string; password: string; reason: "created" | "reset" }

/**
 * Shows a temporary password exactly once. The parent keeps it only in component state and clears it on close; it is
 * never put in the URL, a query cache, storage or a log. Closing the dialog is the only way to dismiss it.
 */
export function TemporaryPasswordDialog({ revealed, onClose }: { revealed: RevealedPassword | null; onClose: () => void }) {
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(revealed?.password ?? "");
      setCopyState("copied");
    } catch {
      setCopyState("failed");            // clipboard blocked (insecure origin or permission): the person copies by hand
    }
  };
  const close = () => { setCopyState("idle"); onClose(); };
  return (
    <Dialog open={revealed !== null} title={revealed?.reason === "reset" ? "Password reset" : "User created"} onClose={close}>
      {revealed && (
        <div className="space-y-3 text-sm">
          <p>
            Temporary password for <strong>{revealed.email}</strong>. <strong>It is shown only now</strong> and cannot be retrieved later:
            copy it and give it to the person through a safe channel, and ask them to change it after signing in.
          </p>
          <p className="rounded border border-slate-300 bg-slate-50 p-2">
            <code className="select-all break-all font-mono text-base" data-testid="temporary-password">{revealed.password}</code>
          </p>
          {revealed.reason === "reset" && <Alert kind="info">All of this person&apos;s sessions were ended, so they must sign in again with this password.</Alert>}
          <p role="status" aria-live="polite" className="min-h-[1.25rem] text-xs">
            {copyState === "copied" && "Copied to the clipboard."}
            {copyState === "failed" && "Could not copy automatically. Select the password above and copy it by hand."}
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => { void copy(); }}>Copy password</Button>
            <Button onClick={close}>I have saved it</Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
