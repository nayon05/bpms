import { useEffect, useId, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { useAuth } from "../../app/providers/AuthProvider";
import { groupNav, initials, roleLabel, scopeLabel } from "../../lib/navigation";
import { hasDataScope, itemForPath, mustChangePassword, visibleNav, type NavSection } from "../../lib/permissions";
import { NavIcon } from "./NavIcon";

const CLOSED_SECTIONS_KEY = "bpms.nav.closedSections";

function readClosedSections(): NavSection[] {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(CLOSED_SECTIONS_KEY) ?? "[]");
    return Array.isArray(raw) ? raw.filter((s): s is NavSection => typeof s === "string") : [];
  } catch {
    return [];
  }
}

export interface SidebarProps {
  /** Icon-only rail (desktop). Labels stay available to assistive technology and as tooltips. */
  collapsed?: boolean;
  /** Desktop only: shows the collapse/expand control. */
  onToggleCollapsed?: () => void;
  /** Drawer only: shows a close button. */
  onClose?: () => void;
}

export function Sidebar({ collapsed = false, onToggleCollapsed, onClose }: SidebarProps) {
  const { user, logout } = useAuth();
  const { pathname } = useLocation();
  const groups = groupNav(visibleNav(user));
  const activeSection = itemForPath(pathname)?.section;
  const [closed, setClosed] = useState<NavSection[]>(readClosedSections);
  const baseId = useId();

  // The group holding the current page is opened whenever the page changes (it can be folded again afterwards).
  useEffect(() => {
    if (activeSection) setClosed((prev) => (prev.includes(activeSection) ? prev.filter((s) => s !== activeSection) : prev));
  }, [activeSection, pathname]);

  useEffect(() => {
    try { localStorage.setItem(CLOSED_SECTIONS_KEY, JSON.stringify(closed)); } catch { /* storage unavailable: not remembered */ }
  }, [closed]);

  const toggleSection = (s: NavSection) => setClosed((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));

  return (
    <div className="flex h-full flex-col bg-slate-900 text-slate-300">
      <div className={`flex h-14 shrink-0 items-center border-b border-slate-800 ${collapsed ? "justify-center px-2" : "gap-3 px-4"}`}>
        <Link to="/" className="flex min-w-0 items-center gap-3 rounded-md text-white" title={collapsed ? "Bangladesh Power Monitoring" : undefined}>
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-amber-400 to-orange-500 text-slate-900 shadow-sm">
            <NavIcon name="bolt" className="h-4 w-4" />
          </span>
          {collapsed ? <span className="sr-only">Bangladesh Power Monitoring</span> : (
            <span className="min-w-0 leading-tight">
              <span className="block text-sm font-semibold tracking-wide">BPMS</span>
              <span className="block truncate text-xs text-slate-400">Bangladesh Power Monitoring</span>
            </span>
          )}
        </Link>
        {onClose && (
          <button type="button" onClick={onClose} aria-label="Close menu"
            className="ml-auto rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white">
            <NavIcon name="close" />
          </button>
        )}
      </div>

      <nav aria-label="Main" className={`flex-1 overflow-y-auto py-3 ${collapsed ? "px-2" : "px-3"}`}>
        {!hasDataScope(user) && !collapsed && (
          <p className="mb-3 rounded-md border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-200">
            Your account has no PBS assigned yet, so no data is available.
          </p>
        )}
        {groups.map(({ section, items }, index) => {
          const open = collapsed || !closed.includes(section);
          const listId = `${baseId}-${index}`;
          return (
            <div key={section} className={index > 0 ? (collapsed ? "mt-2 border-t border-slate-800 pt-2" : "mt-4") : ""}>
              {!collapsed && (
                <button type="button" onClick={() => toggleSection(section)} aria-expanded={open} aria-controls={listId}
                  className="mb-1 flex w-full items-center justify-between rounded-md px-2 py-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400 hover:text-slate-200">
                  {section}
                  <NavIcon name="chevron-down" className={`h-3.5 w-3.5 transition-transform ${open ? "" : "-rotate-90"}`} />
                </button>
              )}
              <ul id={listId} hidden={!open} className="space-y-0.5">
                {items.map((item) => (
                  <li key={item.path}>
                    <NavLink to={item.path} title={collapsed ? item.label : undefined} onClick={onClose}
                      className={({ isActive }) => [
                        "group relative flex items-center rounded-md text-sm transition-colors",
                        collapsed ? "justify-center p-2.5" : "gap-3 px-2.5 py-2",
                        isActive ? "bg-slate-800 font-medium text-white" : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-100",
                      ].join(" ")}>
                      {({ isActive }) => (
                        <>
                          {isActive && <span aria-hidden="true" className="absolute inset-y-1.5 left-0 w-1 rounded-r bg-sky-400" />}
                          <NavIcon name={item.icon} className={`h-5 w-5 ${isActive ? "text-sky-400" : "text-slate-500 group-hover:text-slate-300"}`} />
                          <span className={collapsed ? "sr-only" : "truncate"}>{item.label}</span>
                        </>
                      )}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </nav>

      {user && !mustChangePassword(user) && (
        <div className={`border-t border-slate-800 py-2 ${collapsed ? "px-2" : "px-3"}`}>
          <NavLink to="/help" title={collapsed ? "Help" : undefined} onClick={onClose}
            className={({ isActive }) => [
              "group relative flex items-center rounded-md text-sm transition-colors",
              collapsed ? "justify-center p-2.5" : "gap-3 px-2.5 py-2",
              isActive ? "bg-slate-800 font-medium text-white" : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-100",
            ].join(" ")}>
            {({ isActive }) => (
              <>
                {isActive && <span aria-hidden="true" className="absolute inset-y-1.5 left-0 w-1 rounded-r bg-sky-400" />}
                <NavIcon name="help" className={`h-5 w-5 ${isActive ? "text-sky-400" : "text-slate-500 group-hover:text-slate-300"}`} />
                <span className={collapsed ? "sr-only" : "truncate"}>Help</span>
              </>
            )}
          </NavLink>
        </div>
      )}

      {onToggleCollapsed && (
        <div className={`border-t border-slate-800 py-2 ${collapsed ? "px-2" : "px-3"}`}>
          <button type="button" onClick={onToggleCollapsed} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand sidebar" : undefined}
            className={`flex w-full items-center rounded-md text-sm text-slate-400 hover:bg-slate-800/60 hover:text-slate-100 ${collapsed ? "justify-center p-2.5" : "gap-3 px-2.5 py-2"}`}>
            <NavIcon name="sidebar" />
            {!collapsed && <span>Collapse</span>}
          </button>
        </div>
      )}

      {user && (
        <div className={`border-t border-slate-800 ${collapsed ? "flex flex-col items-center gap-2 p-2" : "p-3"}`}>
          <div className={`flex items-center ${collapsed ? "" : "gap-3"}`}>
            <Link to="/profile" onClick={onClose} title={collapsed ? `${user.email} (profile)` : undefined}
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-sky-700 text-xs font-semibold text-white ring-2 ring-slate-800 hover:bg-sky-600">
              <span aria-hidden="true">{initials(user.email)}</span>
              <span className="sr-only">Profile ({user.email})</span>
            </Link>
            {!collapsed && (
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-slate-100" title={user.email}>{user.email}</p>
                <p className="truncate text-xs text-slate-400">{user.roles.map(roleLabel).join(", ")} · {scopeLabel(user)}</p>
              </div>
            )}
          </div>
          <button type="button" onClick={() => void logout()} aria-label="Sign out" title={collapsed ? "Sign out" : undefined}
            className={`flex items-center rounded-md text-sm text-slate-400 hover:bg-slate-800/60 hover:text-slate-100 ${collapsed ? "justify-center p-2.5" : "mt-2 w-full gap-3 px-2.5 py-2"}`}>
            <NavIcon name="logout" />
            {!collapsed && <span>Sign out</span>}
          </button>
        </div>
      )}
    </div>
  );
}
