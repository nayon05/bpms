import { useEffect, useState } from "react";

/**
 * Page 1 for new list criteria (search text, filters). `criteriaKey` identifies what the list is narrowed by, e.g.
 * JSON.stringify of the values sent. The URL offset belongs to the criteria it was set for: when the key changes, the returned
 * offset is 0 at once (the old offset is never requested with the new criteria), the URL is moved to page 1, and only then does
 * the URL offset count again. Paging within the same criteria uses the URL offset as before.
 */
export function useOffsetForCriteria(criteriaKey: string, offset: number, setOffset: (offset: number) => void): number {
  const [offsetFor, setOffsetFor] = useState(criteriaKey);
  useEffect(() => {
    if (offsetFor === criteriaKey) return;
    if (offset !== 0) setOffset(0);           // first move the URL to page 1 ...
    else setOffsetFor(criteriaKey);           // ... and only then let the URL offset count again
  }, [criteriaKey, offsetFor, offset, setOffset]);
  return offsetFor === criteriaKey ? offset : 0;
}
