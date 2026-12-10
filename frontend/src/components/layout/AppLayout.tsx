import { useEffect, useRef, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { usePolicy } from "../../hooks/usePolicy";
import { pageTrail } from "../../lib/navigation";
import { timezoneNotice } from "../../lib/policy";
import { ErrorBoundary } from "../feedback/ErrorBoundary";
import { NavIcon } from "./NavIcon";
import { Sidebar } from "./Sidebar";

const COLLAPSED_KEY = "bpms.nav.collapsed";

function readCollapsed(): boolean {
  try { return localStorage.getItem(COLLAPSED_KEY) === "1"; } catch { return false; }
}

/** Below the md breakpoint the menu is a modal drawer (native <dialog>: focus trap and Esc come from the browser). */
function MenuDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) el.showModal();
    if (!open && el.open) el.close();
  }, [open]);
  return (
    <dialog ref={ref} aria-label="Menu" onClose={onClose}
      className="m-0 h-dvh max-h-none w-full max-w-none bg-transparent p-0 backdrop:bg-slate-950/60 md:hidden">
      {open && (
        <div className="flex h-full">
          <div className="h-full w-72 max-w-[85vw] shadow-2xl"><Sidebar onClose={onClose} /></div>
          <button type="button" tabIndex={-1} aria-label="Close menu" onClick={onClose} className="h-full flex-1 cursor-default" />
        </div>
      )}
    </dialog>
  );
}

export function AppLayout() {
  const { pathname } = useLocation();
  const tzNotice = timezoneNotice(usePolicy());
  const trail = pageTrail(pathname);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    try { localStorage.setItem(COLLAPSED_KEY, collapsed ? "1" : "0"); } catch { /* storage unavailable: not remembered */ }
  }, [collapsed]);

  // A drawer left open while the window grows past the breakpoint would linger as an invisible modal.
  useEffect(() => {
    const mq = typeof window.matchMedia === "function" ? window.matchMedia("(min-width: 768px)") : null;
    if (!mq) return;
    const onChange = (e: MediaQueryListEvent) => { if (e.matches) setDrawerOpen(false); };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:bg-white focus:p-2">Skip to content</a>
      <aside className={`sticky top-0 hidden h-screen shrink-0 transition-[width] duration-200 md:block ${collapsed ? "w-16" : "w-64"}`}>
        <Sidebar collapsed={collapsed} onToggleCollapsed={() => setCollapsed((c) => !c)} />
      </aside>
      <MenuDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur">
          <button type="button" onClick={() => setDrawerOpen(true)} aria-label="Open menu" aria-expanded={drawerOpen}
            className="-ml-1 rounded-md p-1.5 text-slate-600 hover:bg-slate-100 md:hidden">
            <NavIcon name="menu" />
          </button>
          {trail && (
            <p className="flex min-w-0 items-center gap-2 text-sm">
              {trail.section && <><span className="hidden text-slate-500 sm:inline">{trail.section}</span><span aria-hidden="true" className="hidden text-slate-300 sm:inline">/</span></>}
              <span className="truncate font-medium text-slate-900">{trail.label}</span>
            </p>
          )}
        </header>
        {tzNotice && <div role="alert" className="border-b border-amber-300 bg-amber-100 px-4 py-2 text-sm text-amber-900">{tzNotice}</div>}
        <main id="main" className="flex-1 p-4 md:p-6"><ErrorBoundary key={pathname}><Outlet /></ErrorBoundary></main>
      </div>
    </div>
  );
}
