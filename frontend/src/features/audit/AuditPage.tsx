import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import type { AuditLogEntry } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { useApi } from "../../hooks/useApi";
import { usePaging } from "../../hooks/usePaging";
import { buildAuditQuery, EMPTY_AUDIT_FILTERS, auditActionLabel, type AuditFilterErrors, type AuditQuery } from "../../lib/audit";
import { formatDateTime } from "../../lib/format";
import { AuditDetailDialog } from "./AuditDetailDialog";

const DASH = "\u2014";

export function AuditPage() {
  const api = useApi();
  const { limit, offset, setOffset } = usePaging();
  const [form, setForm] = useState(EMPTY_AUDIT_FILTERS);
  const [errors, setErrors] = useState<AuditFilterErrors>({});
  const [applied, setApplied] = useState<AuditQuery>({});
  const [detail, setDetail] = useState<AuditLogEntry | null>(null);

  const set = (key: keyof typeof EMPTY_AUDIT_FILTERS, value: string) => setForm((p) => ({ ...p, [key]: value }));
  const apply = (e: FormEvent) => {
    e.preventDefault();
    const r = buildAuditQuery(form);
    if (!r.ok) { setErrors(r.errors); return; }
    setErrors({});
    setOffset(0);
    setApplied(r.query);
  };
  const clear = () => { setForm(EMPTY_AUDIT_FILTERS); setErrors({}); setApplied({}); setOffset(0); };

  const query = useQuery({
    queryKey: ["audit-logs", { limit, offset, applied }],
    queryFn: () => api.auditLogs.list({ limit, offset, ...applied }),
    placeholderData: keepPreviousData,
  });

  const columns = [
    col<AuditLogEntry>("When", (a) => formatDateTime(a.occurred_at)),
    col<AuditLogEntry>("Who", (a) => a.actor_email ?? (a.actor_user_id === null ? DASH : `User #${a.actor_user_id}`)),
    col<AuditLogEntry>("Action", (a) => <span>{auditActionLabel(a.action)}{auditActionLabel(a.action) !== a.action && <span className="ml-1 text-xs text-slate-500"><code>{a.action}</code></span>}</span>),
    col<AuditLogEntry>("Subject", (a) => `${a.entity_type}${a.entity_id ? ` #${a.entity_id}` : ""}`),
    col<AuditLogEntry>("Request", (a) => (a.request_id ? <code className="text-xs">{a.request_id}</code> : DASH)),
    col<AuditLogEntry>("Details", (a) => <Button variant="ghost" onClick={() => setDetail(a)} aria-label={`Details of audit entry ${a.id}`}>Details</Button>),
  ];

  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Audit log</h1>
      <p className="text-sm text-slate-600">
        Who changed what, newest first. The log is append-only: entries cannot be edited or deleted from here or from the API.
        Passwords, tokens and other secrets are never recorded. Dates are Dhaka days.
      </p>
      <form onSubmit={apply} className="flex flex-wrap items-end gap-3" aria-label="Audit filters">
        <Field id="audit-from" label="From date" error={errors.date_from}><Input id="audit-from" type="date" value={form.date_from} onChange={(e) => set("date_from", e.target.value)} /></Field>
        <Field id="audit-to" label="To date" error={errors.date_to}><Input id="audit-to" type="date" value={form.date_to} onChange={(e) => set("date_to", e.target.value)} /></Field>
        <Field id="audit-action" label="Action starts with" error={errors.action_prefix} hint="For example user. or auth."><Input id="audit-action" value={form.action_prefix} onChange={(e) => set("action_prefix", e.target.value)} /></Field>
        <Field id="audit-entity" label="Subject type" error={errors.entity_type} hint="For example user, pbs"><Input id="audit-entity" value={form.entity_type} onChange={(e) => set("entity_type", e.target.value)} /></Field>
        <Field id="audit-entity-id" label="Subject id" error={errors.entity_id}><Input id="audit-entity-id" value={form.entity_id} onChange={(e) => set("entity_id", e.target.value)} /></Field>
        <Field id="audit-actor" label="Actor user id" error={errors.actor_user_id}><Input id="audit-actor" inputMode="numeric" value={form.actor_user_id} onChange={(e) => set("actor_user_id", e.target.value)} /></Field>
        <Field id="audit-request" label="Request id" error={errors.request_id}><Input id="audit-request" value={form.request_id} onChange={(e) => set("request_id", e.target.value)} /></Field>
        <div className="flex gap-2"><Button type="submit">Apply filters</Button><Button type="button" variant="secondary" onClick={clear}>Clear</Button></div>
      </form>

      <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage="No audit entries match these filters.">
        {(p) => (
          <>
            <DataTable data={p.items} columns={columns} caption="Audit log" />
            <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
          </>
        )}
      </QueryState>
      <AuditDetailDialog entry={detail} onClose={() => setDetail(null)} />
    </div>
  );
}
