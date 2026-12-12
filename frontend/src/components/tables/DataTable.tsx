import { flexRender, getCoreRowModel, useReactTable, type ColumnDef } from "@tanstack/react-table";
import type { ReactNode } from "react";

export interface DataTableProps<T> {
  data: readonly T[];
  columns: ColumnDef<T, unknown>[];
  caption: string;
}

export function DataTable<T>({ data, columns, caption }: DataTableProps<T>) {
  const table = useReactTable({ data: data as T[], columns, getCoreRowModel: getCoreRowModel() });
  return (
    // A wide table scrolls sideways: the box is a named, focusable region so keyboard users can scroll it with the arrow keys
    // (WCAG 2.1.1; axe scrollable-region-focusable). The focus outline comes from the global :focus-visible style.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrollable region must be focusable (axe scrollable-region-focusable)
    <div className="overflow-x-auto" role="region" aria-label={caption} tabIndex={0}>
      <table className="min-w-full border-collapse text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          {table.getHeaderGroups().map((hg) => (
            <tr key={hg.id} className="border-b border-slate-300 bg-slate-100 text-left">
              {hg.headers.map((h) => (
                <th key={h.id} scope="col" className="px-3 py-2 font-semibold">
                  {h.isPlaceholder ? null : flexRender(h.column.columnDef.header, h.getContext())}
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr key={row.id} className="border-b border-slate-200 hover:bg-slate-50">
              {row.getVisibleCells().map((cell) => (
                <td key={cell.id} className="px-3 py-2 align-top">{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Display column helper: avoids mixed accessor value types so ColumnDef<T, unknown>[] always type-checks. */
export function col<T>(header: string, cell: (row: T) => ReactNode, id?: string): ColumnDef<T, unknown> {
  return { id: id ?? header, header, cell: ({ row }) => cell(row.original) };
}
