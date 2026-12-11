import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../../app/providers/AuthProvider";
import { todayInTz } from "../../lib/dates";
import { formatDateTime, relativeAge } from "../../lib/format";
import {
  badgeText, isUnread, markRead, notificationSources, openFlagsNotification, parseReadState, pipelineNotifications,
  readStateKey, reviewNotification, reviewWindow, sortNotifications, unreadCount, type AppNotification, type ReadState,
} from "../../lib/notifications";
import { NavIcon } from "./NavIcon";

const POLL_MS = 60_000;

function loadRead(userId: number): ReadState {
  try { return parseReadState(localStorage.getItem(readStateKey(userId))); } catch { return {}; }
}

const DOT: Record<AppNotification["severity"], string> = { critical: "bg-red-500", warning: "bg-amber-500", info: "bg-sky-500" };

/**
 * Bell in the top bar. Notifications are built from live data the server already scopes to this account
 * (see lib/notifications.ts); there is no separate notification store, so read/unread is kept per browser.
 */
export function NotificationMenu() {
  const { user, api } = useAuth();
  const sources = notificationSources(user);
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const [read, setRead] = useState<ReadState>(() => (user ? loadRead(user.id) : {}));
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const win = reviewWindow(todayInTz());

  const review = useQuery({
    queryKey: ["entries", "notifications", win.from, win.to],
    enabled: sources.reviewQueue,
    refetchInterval: POLL_MS,
    queryFn: () => api.entries.list({ status: "SUBMITTED", date_from: win.from, date_to: win.to, limit: 1, offset: 0 }),
  });
  const flags = useQuery({
    queryKey: ["anomalies", "notifications"],
    enabled: sources.openFlags,
    refetchInterval: POLL_MS,
    queryFn: () => api.anomalies.list({ status: "OPEN", limit: 1, offset: 0 }),
  });
  const pipeline = useQuery({
    queryKey: ["pipeline-status"],
    enabled: sources.pipeline,
    refetchInterval: POLL_MS,
    queryFn: () => api.forecasting.status(),
  });

  const items = useMemo(() => sortNotifications([
    ...(review.data ? [reviewNotification(review.data.total, new Date(review.dataUpdatedAt).toISOString())] : []),
    ...(flags.data ? [openFlagsNotification(flags.data.total, flags.data.items[0])] : []),
    ...(pipeline.data ? pipelineNotifications(pipeline.data) : []),
  ].filter((n): n is AppNotification => n !== null)), [review.data, review.dataUpdatedAt, flags.data, pipeline.data]);

  const unread = unreadCount(items, read);
  const enabled = [sources.reviewQueue && review, sources.openFlags && flags, sources.pipeline && pipeline].filter((q) => q !== false);
  const loading = enabled.some((q) => q.isPending);
  const failed = enabled.some((q) => q.isError);

  const save = useCallback((next: ReadState) => {
    setRead(next);
    if (!user) return;
    try { localStorage.setItem(readStateKey(user.id), JSON.stringify(next)); } catch { /* storage unavailable: not remembered */ }
  }, [user]);

  // Close on navigation, outside click and Escape (focus goes back to the bell).
  useEffect(() => { setOpen(false); }, [pathname]);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); buttonRef.current?.focus(); } };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);

  if (!user) return null;
  const label = unread > 0 ? `Notifications, ${unread} unread` : "Notifications";

  return (
    <div ref={rootRef} className="relative">
      <button ref={buttonRef} type="button" onClick={() => setOpen((o) => !o)} aria-label={label} title="Notifications"
        aria-expanded={open} aria-controls={panelId}
        className="relative flex h-9 w-9 items-center justify-center rounded-md text-slate-400 hover:bg-slate-800/60 hover:text-slate-100">
        <NavIcon name="bell" />
        {unread > 0 && (
          <span aria-hidden="true"
            className="absolute right-0.5 top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold leading-none text-white ring-2 ring-slate-900">
            {badgeText(unread)}
          </span>
        )}
      </button>

      {open && (
        <div id={panelId} role="region" aria-label="Notifications"
          className="fixed inset-x-2 top-16 z-40 overflow-hidden rounded-lg border border-slate-200 bg-white text-slate-900 shadow-xl sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-2 sm:w-96">
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
            <h2 className="text-sm font-semibold">Notifications</h2>
            {unread > 0 && (
              <button type="button" onClick={() => save(markRead(read, items, items))}
                className="rounded px-1 text-xs font-medium text-sky-700 hover:text-sky-900 hover:underline">
                Mark all as read
              </button>
            )}
          </div>

          <div className="max-h-[min(24rem,calc(100dvh-8rem))] overflow-y-auto">
            {failed && (
              <p role="alert" className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900">
                Some notifications could not be loaded. They will be retried automatically.
              </p>
            )}
            {items.length === 0 ? (
              <p className="px-4 py-8 text-center text-sm text-slate-500">
                {loading ? "Checking for notifications…" : "You're all caught up."}
              </p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {items.map((n) => {
                  const fresh = isUnread(n, read);
                  return (
                    <li key={n.id}>
                      <Link to={n.href} onClick={() => { save(markRead(read, [n], items)); setOpen(false); }}
                        className={`flex gap-3 px-4 py-3 hover:bg-slate-50 ${fresh ? "bg-sky-50/50" : ""}`}>
                        <span aria-hidden="true" className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${fresh ? DOT[n.severity] : "bg-transparent"}`} />
                        <span className="min-w-0 flex-1">
                          <span className={`block text-sm ${fresh ? "font-semibold text-slate-900" : "font-medium text-slate-700"}`}>
                            {n.title}{fresh && <span className="sr-only"> (unread)</span>}
                          </span>
                          <span className="mt-0.5 block text-sm text-slate-600">{n.message}</span>
                          {n.at && (
                            <time dateTime={n.at} title={formatDateTime(n.at)} className="mt-1 block text-xs text-slate-500">
                              {relativeAge(n.at)}
                            </time>
                          )}
                        </span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <p className="border-t border-slate-200 bg-slate-50 px-4 py-2 text-xs text-slate-500">
            Built from live data and refreshed every minute; read status is kept on this device.
          </p>
        </div>
      )}
    </div>
  );
}
