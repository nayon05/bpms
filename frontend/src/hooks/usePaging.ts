import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { DEFAULT_LIMIT, readPaging, writePaging, type Paging } from "../lib/paging";

const DEFAULTS: Paging = { limit: DEFAULT_LIMIT, offset: 0 };

/** limit/offset kept in the URL query string, so pages are shareable and the back button works. */
export function usePaging() {
  const [params, setParams] = useSearchParams();
  const paging = useMemo(() => readPaging(params, DEFAULTS), [params]);
  const setOffset = useCallback((offset: number) => setParams((p) => writePaging(p, { limit: paging.limit, offset }, DEFAULTS), { replace: true }), [setParams, paging.limit]);
  const setLimit = useCallback((limit: number) => setParams((p) => writePaging(p, { limit, offset: 0 }, DEFAULTS), { replace: true }), [setParams]);
  return { ...paging, setOffset, setLimit, params, setParams };
}
