/** Placeholder blocks shown while data loads, so the page keeps its shape. Announced once as "Loading…" (not per block). */
export function Skeleton({ blocks = 3, height = "h-24" }: { blocks?: number; height?: string }) {
  return (
    <div role="status" aria-busy="true" className="space-y-3">
      <span className="sr-only">Loading…</span>
      {Array.from({ length: blocks }, (_, i) => (
        <div key={i} aria-hidden="true" className={`${height} animate-pulse rounded border border-slate-200 bg-slate-100`} />
      ))}
    </div>
  );
}
