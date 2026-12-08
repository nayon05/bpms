import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { Alert } from "../../components/feedback/Alert";
import { canAccessPath, forcedPasswordRedirect } from "../../lib/permissions";
import { useAuth } from "../providers/AuthProvider";

export function RequireAuth({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const location = useLocation();
  if (status === "loading") return <p role="status" className="p-6 text-center text-sm">Loading your session…</p>;
  if (status === "anonymous") return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  const forced = forcedPasswordRedirect(user, location.pathname);   // temporary password: only the profile page works
  if (forced) return <Navigate to={forced} replace state={{ forcedPasswordChange: true }} />;
  return <>{children}</>;
}

/** UX guard only. The server enforces permissions and PBS scope on every request. */
export function Guarded({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const { pathname } = useLocation();
  if (!canAccessPath(user, pathname)) {
    return <Alert kind="error" title="You do not have access to this page">Ask an administrator if you need it.</Alert>;
  }
  return <>{children}</>;
}
