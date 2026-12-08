import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useAuth } from "../../app/providers/AuthProvider";
import type { SessionRow } from "../../lib/sessions";
import { Alert } from "../../components/feedback/Alert";
import { QueryState } from "../../components/feedback/QueryState";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Card } from "../../components/ui/Card";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { useApi } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { formatDateTime, relativeAge } from "../../lib/format";
import { arrangeSessions, describeUserAgent, otherSessionCount } from "../../lib/sessions";

/** B7: the person's own signed-in devices. The server only ever returns the caller's sessions. */
export function SessionsCard() {
  const api = useApi();
  const { logout } = useAuth();
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: () => api.auth.sessions() });
  const current = useQuery({ queryKey: ["sessions", "current"], queryFn: () => api.auth.currentSessionId() });
  const rows = useMemo(() => arrangeSessions(sessions.data ?? [], current.data), [sessions.data, current.data]);
  const [target, setTarget] = useState<SessionRow | null>(null);
  const [confirmOthers, setConfirmOthers] = useState(false);

  const revoke = useApiMutation<SessionRow, void>({
    mutationFn: (s) => api.auth.revokeSession(s.id),
    invalidate: [["sessions"]],
    successMessage: (_d, s) => (s.current ? "Signed out of this device." : "Signed out of that device."),
    onSuccess: (_d, s) => { setTarget(null); if (s.current) void logout(); },
  });
  const revokeOthers = useApiMutation<void, { revoked: number }>({
    mutationFn: () => api.auth.revokeOtherSessions(),
    invalidate: [["sessions"]],
    successMessage: (d) => `Signed out of ${d.revoked} other device(s).`,
    onSuccess: () => setConfirmOthers(false),
  });

  return (
    <Card title="Signed-in devices">
      <div className="space-y-3">
        <p className="text-sm text-slate-700">
          Each entry is a browser that is signed in to your account. Signing a device out ends its session; it may keep working for a few minutes
          until its short-lived access token expires.
        </p>
        {current.isError && (
          <Alert kind="warning">Could not tell which device is this one, so "Sign out all other devices" is unavailable. Devices can still be signed out one by one.</Alert>
        )}
        <QueryState query={sessions} emptyMessage="No active sessions." isEmpty={(d) => d.length === 0}>
          {() => (
            <ul className="divide-y divide-slate-200" aria-label="Signed-in devices">
              {rows.map((s) => (
                <li key={s.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                  <div className="mr-auto">
                    <div className="font-medium">
                      {describeUserAgent(s.user_agent)} {s.current && <Badge tone="good">This device</Badge>}
                    </div>
                    <div className="text-xs text-slate-600">
                      {s.ip_address ?? "Unknown address"} · signed in {formatDateTime(s.signed_in_at)} · last active {relativeAge(s.last_active_at)}
                    </div>
                  </div>
                  <Button variant="secondary" onClick={() => setTarget(s)} aria-label={`Sign out ${describeUserAgent(s.user_agent)}${s.current ? " (this device)" : ""}`}>
                    Sign out
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </QueryState>
        {otherSessionCount(rows) > 0 && current.data && (
          <Button variant="secondary" onClick={() => setConfirmOthers(true)}>Sign out all other devices</Button>
        )}
      </div>
      <ConfirmDialog
        open={target !== null}
        title="Sign out device"
        message={target?.current ? "This will sign you out of this browser." : "That device will have to sign in again."}
        confirmLabel="Sign out"
        danger
        pending={revoke.isPending}
        error={revoke.formError}
        onCancel={() => setTarget(null)}
        onConfirm={() => target && revoke.mutate(target)}
      />
      <ConfirmDialog
        open={confirmOthers}
        title="Sign out all other devices"
        message="Every other browser signed in to your account will have to sign in again. This device stays signed in."
        confirmLabel="Sign out others"
        danger
        pending={revokeOthers.isPending}
        error={revokeOthers.formError}
        onCancel={() => setConfirmOthers(false)}
        onConfirm={() => revokeOthers.mutate()}
      />
    </Card>
  );
}
