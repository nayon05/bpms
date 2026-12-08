import type { AuditLogEntry } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Dialog } from "../../components/ui/Dialog";
import { formatDateTime } from "../../lib/format";
import { auditActionLabel, diffAudit } from "../../lib/audit";

const DASH = "\u2014";

/** What one audit entry changed. Values are shown exactly as recorded (secrets were redacted before they were stored). */
export function AuditDetailDialog({ entry, onClose }: { entry: AuditLogEntry | null; onClose: () => void }) {
  const rows = entry ? diffAudit(entry.old_values, entry.new_values) : [];
  return (
    <Dialog open={entry !== null} title={entry ? auditActionLabel(entry.action) : "Audit entry"} onClose={onClose}>
      {entry && (
        <div className="space-y-3 text-sm">
          <dl className="grid grid-cols-[8rem_1fr] gap-y-1">
            <dt className="font-medium">When</dt><dd>{formatDateTime(entry.occurred_at)}</dd>
            <dt className="font-medium">Who</dt><dd>{entry.actor_email ?? (entry.actor_user_id === null ? "No signed-in user" : `User #${entry.actor_user_id}`)}</dd>
            <dt className="font-medium">Action</dt><dd><code>{entry.action}</code></dd>
            <dt className="font-medium">Subject</dt><dd>{entry.entity_type}{entry.entity_id ? ` #${entry.entity_id}` : ""}</dd>
            <dt className="font-medium">Request id</dt><dd><code>{entry.request_id ?? DASH}</code></dd>
            <dt className="font-medium">IP address</dt><dd>{entry.ip_address ?? DASH}</dd>
            <dt className="font-medium">Browser</dt><dd className="break-words">{entry.user_agent ?? DASH}</dd>
          </dl>
          {rows.length === 0 ? (
            <p className="text-slate-600">This entry recorded no field values.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left">
                <caption className="sr-only">Recorded values</caption>
                <thead>
                  <tr className="border-b border-slate-300"><th scope="col" className="py-1 pr-2">Field</th><th scope="col" className="py-1 pr-2">Before</th><th scope="col" className="py-1">After</th></tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.field} className="border-b border-slate-200 align-top">
                      <th scope="row" className="py-1 pr-2 font-mono font-normal">{r.field}</th>
                      <td className="py-1 pr-2 break-all">{r.before}</td>
                      <td className="py-1 break-all">{r.after}{r.redacted && <span className="ml-1 text-xs text-slate-600">(value withheld)</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex justify-end"><Button variant="secondary" onClick={onClose}>Close</Button></div>
        </div>
      )}
    </Dialog>
  );
}
