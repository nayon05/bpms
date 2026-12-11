import { Link } from "react-router-dom";
import { useAuth } from "../../app/providers/AuthProvider";
import { initials, roleLabel, scopeLabel } from "../../lib/navigation";
import { NavIcon } from "./NavIcon";

/**
 * The signed-in user: avatar (link to the profile page), email, role and data scope, and Sign out.
 * Moved unchanged from the sidebar footer into the top bar, laid out in one row. On narrow screens the
 * email/role text and the "Sign out" label give way to the avatar and the icon; both keep their accessible names.
 */
export function UserProfile() {
  const { user, logout } = useAuth();
  if (!user) return null;
  return (
    <div className="flex min-w-0 items-center gap-1">
      <div className="flex min-w-0 items-center gap-3">
        <Link to="/profile" title={`${user.email} (profile)`}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-sky-700 text-xs font-semibold text-white ring-2 ring-slate-800 hover:bg-sky-600">
          <span aria-hidden="true">{initials(user.email)}</span>
          <span className="sr-only">Profile ({user.email})</span>
        </Link>
        <div className="hidden min-w-0 max-w-[14rem] lg:block">
          <p className="truncate text-sm font-medium text-slate-100" title={user.email}>{user.email}</p>
          <p className="truncate text-xs text-slate-400">{user.roles.map(roleLabel).join(", ")} · {scopeLabel(user)}</p>
        </div>
      </div>
      <button type="button" onClick={() => void logout()} aria-label="Sign out" title="Sign out"
        className="flex shrink-0 items-center gap-2 rounded-md p-2 text-sm text-slate-400 hover:bg-slate-800/60 hover:text-slate-100 lg:ml-2 lg:px-2.5">
        <NavIcon name="logout" />
        <span className="hidden lg:inline">Sign out</span>
      </button>
    </div>
  );
}
