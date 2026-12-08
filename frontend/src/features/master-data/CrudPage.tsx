import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { useEffect, useState, type ComponentType } from "react";
import { useForm, type DefaultValues, type FieldValues, type Path, type Resolver, type UseFormReturn } from "react-hook-form";
import type { ZodType } from "zod";
import type { Api } from "../../api/endpoints";
import type { Page } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { FormDialog } from "../../components/forms/FormDialog";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { usePaging } from "../../hooks/usePaging";
import { can, type Permission } from "../../lib/permissions";

export interface CrudConfig<T extends { id: number }, F extends FieldValues> {
  title: string;
  /** Singular noun for messages, e.g. "zone". */
  entity: string;
  queryKey: string;
  manage: Permission;
  list: (api: Api, q: { limit: number; offset: number }) => Promise<Page<T>>;
  create: (api: Api, payload: unknown) => Promise<unknown>;
  update: (api: Api, id: number, payload: unknown) => Promise<unknown>;
  remove: (api: Api, id: number) => Promise<void>;
  columns: ColumnDef<T, unknown>[];
  /** Strings in, strings out (no transforms): conversion to API types happens in toPayload. */
  schema: ZodType<F>;
  defaults: (item: T | null) => F;
  toPayload: (values: F, editing: T | null) => unknown;
  Fields: ComponentType<{ form: UseFormReturn<F>; editing: T | null }>;
  describe: (item: T) => string;
  intro?: string;
}

/** Reference pattern for a master-data screen: paginated table, create/edit dialog, confirmed delete, permission-gated actions. */
export function CrudPage<T extends { id: number }, F extends FieldValues>({ config }: { config: CrudConfig<T, F> }) {
  const api = useApi();
  const user = useCurrentUser();
  const canManage = can(user, config.manage);
  const { limit, offset, setOffset } = usePaging();
  const query = useQuery({
    queryKey: [config.queryKey, limit, offset],
    queryFn: () => config.list(api, { limit, offset }),
    placeholderData: keepPreviousData,
  });

  const [editing, setEditing] = useState<T | "new" | null>(null);
  const [deleting, setDeleting] = useState<T | null>(null);
  const editingItem = editing !== null && editing !== "new" ? editing : null;
  const { schema, defaults } = config;

  const form = useForm<F>({ resolver: zodResolver(schema as never) as unknown as Resolver<F>, defaultValues: defaults(null) as DefaultValues<F> });
  const reset = form.reset;
  useEffect(() => {
    if (editing !== null) reset(defaults(editing === "new" ? null : editing) as DefaultValues<F>);
  }, [editing, defaults, reset]);

  const invalidate = [[config.queryKey], ["lookup"]];
  const save = useApiMutation<F, unknown>({
    mutationFn: (values) => (editingItem ? config.update(api, editingItem.id, config.toPayload(values, editingItem)) : config.create(api, config.toPayload(values, null))),
    invalidate,
    successMessage: `The ${config.entity} was saved.`,
    onSuccess: () => setEditing(null),
    onFieldErrors: (errors) => {
      for (const [field, message] of Object.entries(errors)) if (field !== "_form") form.setError(field as Path<F>, { message });
    },
  });
  const remove = useApiMutation<T, void>({
    mutationFn: (item) => config.remove(api, item.id),
    invalidate,
    successMessage: `The ${config.entity} was deleted.`,
    onSuccess: () => setDeleting(null),
  });

  const columns = canManage
    ? [...config.columns, col<T>("Actions", (row) => (
        <div className="flex gap-1">
          <Button variant="ghost" onClick={() => { save.clearError(); setEditing(row); }} aria-label={`Edit ${config.describe(row)}`}>Edit</Button>
          <Button variant="ghost" onClick={() => { remove.clearError(); setDeleting(row); }} aria-label={`Delete ${config.describe(row)}`}>Delete</Button>
        </div>
      ))]
    : config.columns;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">{config.title}</h1>
        {canManage && <Button onClick={() => { save.clearError(); setEditing("new"); }}>Add {config.entity}</Button>}
      </div>
      {config.intro && <p className="text-sm text-slate-600">{config.intro}</p>}
      {!canManage && <p className="text-xs text-slate-600">You can view this list but not change it.</p>}

      <QueryState query={query} isEmpty={(p) => p.total === 0} emptyMessage={`No ${config.entity} records yet.`}>
        {(p) => (
          <>
            <DataTable data={p.items} columns={columns} caption={config.title} />
            <PaginationBar total={p.total} limit={p.limit} offset={p.offset} shown={p.items.length} onChange={setOffset} />
          </>
        )}
      </QueryState>

      <FormDialog
        open={editing !== null}
        title={editingItem ? `Edit ${config.entity}` : `Add ${config.entity}`}
        onClose={() => setEditing(null)}
        onSubmit={() => void form.handleSubmit((values) => save.mutate(values))()}
        pending={save.isPending}
        error={save.formError}
        requestId={save.requestId}
      >
        <config.Fields form={form} editing={editingItem} />
      </FormDialog>

      <ConfirmDialog
        open={deleting !== null}
        title={`Delete ${config.entity}`}
        message={deleting ? `Delete ${config.describe(deleting)}? Records that are still in use cannot be deleted.` : ""}
        confirmLabel="Delete"
        danger
        pending={remove.isPending}
        error={remove.formError}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </div>
  );
}
