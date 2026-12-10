import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { useEffect, useState, type ComponentType } from "react";
import { useForm, type DefaultValues, type FieldValues, type Path, type Resolver, type UseFormReturn } from "react-hook-form";
import type { ZodType } from "zod";
import type { Api } from "../../api/endpoints";
import type { Page } from "../../api/types";
import { QueryState } from "../../components/feedback/QueryState";
import { Field } from "../../components/forms/Field";
import { FormDialog } from "../../components/forms/FormDialog";
import { SearchField } from "../../components/forms/SearchField";
import { col, DataTable } from "../../components/tables/DataTable";
import { PaginationBar } from "../../components/tables/PaginationBar";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Select } from "../../components/ui/Input";
import { useApi, useCurrentUser } from "../../hooks/useApi";
import { useApiMutation } from "../../hooks/useApiMutation";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import { useOffsetForCriteria } from "../../hooks/useOffsetForCriteria";
import { usePaging } from "../../hooks/usePaging";
import { can, type Permission } from "../../lib/permissions";

/** Query sent by a list screen: paging, plus `q` and filter values only when they are set. */
export type CrudListQuery = { limit: number; offset: number; q?: string } & Record<string, string | number | undefined>;

/** A server-side dropdown filter: `key` is the list endpoint's query parameter; "" (the "All" option) sends nothing. */
export interface CrudFilter {
  key: string;
  label: string;
  allLabel?: string;
  /** Called as a hook inside the filter's own component, so it may use query hooks (e.g. the authorized Zone list). */
  useOptions: () => readonly { value: string; label: string }[];
}

export interface CrudConfig<T extends { id: number }, F extends FieldValues> {
  title: string;
  /** Singular noun for messages, e.g. "zone". */
  entity: string;
  queryKey: string;
  manage: Permission;
  /** `q` and filter keys are present only when configured and set. */
  list: (api: Api, q: CrudListQuery) => Promise<Page<T>>;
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
  /** Optional server-side text search (the list endpoint must accept `q`). Omitted = no search box, nothing changes. */
  search?: { label: string; placeholder?: string };
  /** Optional server-side filters (each endpoint parameter must exist). Omitted = none, nothing changes. */
  filters?: readonly CrudFilter[];
}

function FilterSelect({ id, filter, value, onChange }: { id: string; filter: CrudFilter; value: string; onChange: (v: string) => void }) {
  const options = filter.useOptions();
  return (
    <div className="w-48">
      <Field id={id} label={filter.label}>
        <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{filter.allLabel ?? "All"}</option>
          {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </Select>
      </Field>
    </div>
  );
}

const NO_FILTERS: Record<string, string> = {};

/** Reference pattern for a master-data screen: paginated table, create/edit dialog, confirmed delete, permission-gated actions. */
export function CrudPage<T extends { id: number }, F extends FieldValues>({ config }: { config: CrudConfig<T, F> }) {
  const api = useApi();
  const user = useCurrentUser();
  const canManage = can(user, config.manage);
  const { limit, offset, setOffset } = usePaging();
  const [searchText, setSearchText] = useState("");
  const q = useDebouncedValue(searchText.trim(), 300);          // typing is debounced; filter choices apply at once
  const [filterValues, setFilterValues] = useState<Record<string, string>>(NO_FILTERS);
  const activeFilters = Object.fromEntries((config.filters ?? []).filter((f) => filterValues[f.key]).map((f) => [f.key, filterValues[f.key] as string]));
  const criteria: Record<string, string> = { ...(config.search && q ? { q } : {}), ...activeFilters };
  const criteriaKey = JSON.stringify(criteria);
  const effectiveOffset = useOffsetForCriteria(criteriaKey, offset, setOffset);   // new criteria start at page 1
  const query = useQuery({
    queryKey: [config.queryKey, limit, effectiveOffset, criteriaKey],
    queryFn: () => config.list(api, { limit, offset: effectiveOffset, ...criteria }),
    placeholderData: keepPreviousData,                   // the previous results stay on screen while new results load
  });
  const filtering = Object.keys(activeFilters).length > 0;
  const searching = (config.search !== undefined && q !== "") || filtering;
  const anyInput = searchText !== "" || filtering;
  const resetAll = () => { setSearchText(""); setFilterValues(NO_FILTERS); };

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
      {(config.search || config.filters) && (
        <div className="flex flex-wrap items-end gap-3">
          {config.search && (
            <SearchField id={`${config.queryKey}-search`} label={config.search.label} value={searchText} onChange={setSearchText}
              {...(config.search.placeholder ? { placeholder: config.search.placeholder } : {})} />
          )}
          {config.filters?.map((f) => (
            <FilterSelect key={f.key} id={`${config.queryKey}-filter-${f.key}`} filter={f} value={filterValues[f.key] ?? ""}
              onChange={(v) => setFilterValues((prev) => ({ ...prev, [f.key]: v }))} />
          ))}
          {config.filters && anyInput && <div className="mb-3"><Button variant="secondary" onClick={resetAll}>Reset filters</Button></div>}
        </div>
      )}

      <QueryState query={query} isEmpty={(p) => p.total === 0 && !searching} emptyMessage={`No ${config.entity} records yet.`}>
        {(p) => p.total === 0 ? (
          <div className="py-6 text-center text-sm text-slate-600">
            {filtering ? (
              <>
                <p role="status">No {config.entity} records match the current search and filters.</p>
                <Button variant="secondary" className="mt-2" onClick={resetAll}>Reset filters</Button>
              </>
            ) : (
              <>
                <p role="status">No {config.entity} records match &ldquo;{q}&rdquo;.</p>
                <Button variant="secondary" className="mt-2" onClick={() => setSearchText("")}>Clear search</Button>
              </>
            )}
          </div>
        ) : (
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
