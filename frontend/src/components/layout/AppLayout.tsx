import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../../app/providers/AuthProvider";
import { usePolicy } from "../../hooks/usePolicy";
import { timezoneNotice } from "../../lib/policy";
import { hasDataScope, visibleNav, type NavSection } from "../../lib/permissions";
import { ErrorBoundary } from "../feedback/ErrorBoundary";
import { Button } from "../ui/Button";

const SECTIONS: NavSection[] = ["Forecasting", "Operations", "Administration"];

export function AppLayout() {
  const { user, logout } = useAuth();
  const nav = visibleNav(user);
  const { pathname } = useLocation();
  const tzNotice = timezoneNotice(usePolicy());
  return (
    <div className="flex min-h-screen flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:bg-white focus:p-2">Skip to content</a>
      <header className="flex items-center justify-between bg-slate-900 px-4 py-2 text-white">
        <Link to="/" className="font-semibold">Bangladesh Power Monitoring</Link>
        <div className="flex items-center gap-3 text-sm">
          <Link to="/profile" className="underline">{user?.email}</Link>
          <Button variant="secondary" onClick={() => void logout()}>Sign out</Button>
        </div>
      </header>
      {tzNotice && <div role="alert" className="border-b border-amber-300 bg-amber-100 px-4 py-2 text-sm text-amber-900">{tzNotice}</div>}
      <div className="flex flex-1 flex-col md:flex-row">
        <nav aria-label="Main" className="w-full shrink-0 border-b border-slate-200 bg-white p-3 md:w-60 md:border-b-0 md:border-r">
          {!hasDataScope(user) && <p className="text-sm text-slate-600">Your account has no PBS assigned yet, so no data is available.</p>}
          {SECTIONS.map((section) => {
            const items = nav.filter((i) => i.section === section);
            if (items.length === 0) return null;
            return (
              <div key={section} className="mb-3">
                <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{section}</p>
                <ul>
                  {items.map((i) => (
                    <li key={i.path}>
                      <NavLink to={i.path} className={({ isActive }) => `block rounded px-2 py-1 text-sm ${isActive ? "bg-blue-100 font-semibold text-blue-900" : "hover:bg-slate-100"}`}>
                        {i.label}
                      </NavLink>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </nav>
        <main id="main" className="flex-1 p-4"><ErrorBoundary key={pathname}><Outlet /></ErrorBoundary></main>
      </div>
    </div>
  );
}
