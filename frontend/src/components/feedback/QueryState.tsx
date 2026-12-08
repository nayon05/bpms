import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { ApiError } from "../../api/http";
import { Button } from "../ui/Button";
import { Alert } from "./Alert";

export interface QueryStateProps<T> {
  query: UseQueryResult<T>;
  /** Return true to show the empty state instead of children. */
  isEmpty?: (data: T) => boolean;
  emptyMessage?: string;
  /** Replaces the plain "Loading…" text, for example with a skeleton that keeps the layout from jumping. */
  loading?: ReactNode;
  children: (data: T) => ReactNode;
}

/** One place for loading / empty / error / unauthorized / stale-data presentation. */
export function QueryState<T>({ query, isEmpty, emptyMessage = "Nothing to show yet.", loading, children }: QueryStateProps<T>) {
  const { data, error, isPending, isError, isFetching, refetch } = query;

  if (isPending) {
    if (loading !== undefined) return <>{loading}</>;
    return <p role="status" aria-live="polite" className="py-6 text-center text-sm text-slate-600">Loading…</p>;
  }
  if (isError && data === undefined) {
    const err = error instanceof ApiError ? error : null;
    if (err && (err.status === 401 || err.status === 403)) {
      return <Alert kind="error" title="You do not have access to this information">Ask an administrator if you need it.</Alert>;
    }
    if (err && err.status === 404) return <Alert kind="warning" title="Not found">{err.message}</Alert>;
    return (
      <Alert kind="error" title="Something went wrong">
        <p>{err?.message ?? "Unexpected error"}</p>
        {err?.requestId && <p className="text-xs">Reference: {err.requestId}</p>}
        <Button variant="secondary" className="mt-2" onClick={() => void refetch()}>Try again</Button>
      </Alert>
    );
  }
  if (data === undefined) return null;
  return (
    <div>
      {isError && (
        <div className="mb-2">
          <Alert kind="warning" title="Showing the last loaded data">
            Refreshing failed, so this may be out of date.{" "}
            <button className="underline" onClick={() => void refetch()}>Retry</button>
          </Alert>
        </div>
      )}
      {isFetching && !isError && <p className="mb-1 text-xs text-slate-500" role="status">Refreshing…</p>}
      {isEmpty?.(data) ? <p className="py-6 text-center text-sm text-slate-600">{emptyMessage}</p> : children(data)}
    </div>
  );
}
