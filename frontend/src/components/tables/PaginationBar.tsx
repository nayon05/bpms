import { currentPage, offsetForPage, pageCount, rangeLabel } from "../../lib/paging";
import { Button } from "../ui/Button";

export interface PaginationBarProps {
  total: number;
  limit: number;
  offset: number;
  /** Rows on the current page. */
  shown: number;
  onChange: (offset: number) => void;
}

export function PaginationBar({ total, limit, offset, shown, onChange }: PaginationBarProps) {
  const page = currentPage(offset, limit);
  const pages = pageCount(total, limit);
  return (
    <nav aria-label="Pagination" className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
      <p aria-live="polite">{rangeLabel(offset, shown, total)}</p>
      <div className="flex items-center gap-2">
        <Button variant="secondary" disabled={page <= 1} onClick={() => onChange(offsetForPage(page - 1, limit))}>Previous</Button>
        <span>Page {page} of {pages}</span>
        <Button variant="secondary" disabled={page >= pages} onClick={() => onChange(offsetForPage(page + 1, limit))}>Next</Button>
      </div>
    </nav>
  );
}
