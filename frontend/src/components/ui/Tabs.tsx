import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { nextTabIndex } from "../../lib/tabs";

export interface TabDef { id: string; label: string }

export function Tabs({ tabs, active, onChange, label }: { tabs: readonly TabDef[]; active: string; onChange: (id: string) => void; label: string }) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  function onKeyDown(e: KeyboardEvent<HTMLButtonElement>, index: number) {
    const next = nextTabIndex(index, tabs.length, e.key);
    if (next === null) return;
    e.preventDefault();
    const tab = tabs[next];
    if (tab) { onChange(tab.id); refs.current[next]?.focus(); }
  }
  return (
    <div role="tablist" aria-label={label} className="flex gap-1 border-b border-slate-300">
      {tabs.map((t, i) => (
        <button
          key={t.id}
          ref={(el) => { refs.current[i] = el; }}
          role="tab"
          id={`tab-${t.id}`}
          aria-selected={t.id === active}
          aria-controls={`panel-${t.id}`}
          tabIndex={t.id === active ? 0 : -1}
          onClick={() => onChange(t.id)}
          onKeyDown={(e) => onKeyDown(e, i)}
          className={`-mb-px border-b-2 px-3 py-2 text-sm ${t.id === active ? "border-blue-700 font-semibold text-blue-900" : "border-transparent hover:bg-slate-100"}`}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function TabPanel({ id, active, children }: { id: string; active: string; children: ReactNode }) {
  return <div role="tabpanel" id={`panel-${id}`} aria-labelledby={`tab-${id}`} hidden={id !== active} className="pt-4">{id === active ? children : null}</div>;
}
