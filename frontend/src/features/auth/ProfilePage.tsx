import { useAuth } from "../../app/providers/AuthProvider";
import { Alert } from "../../components/feedback/Alert";
import { Badge } from "../../components/ui/Badge";
import { Card } from "../../components/ui/Card";
import { hasDataScope, mustChangePassword } from "../../lib/permissions";
import { ChangePasswordCard } from "./ChangePasswordCard";
import { SessionsCard } from "./SessionsCard";

export function ProfilePage() {
  const { user } = useAuth();
  if (!user) return null;
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-xl font-semibold">Profile</h1>
      {mustChangePassword(user) && (
        <Alert kind="warning" title="Change your temporary password to continue">
          An administrator set this password for you. Choose your own below; until you do, nothing else in the application is available.
          You will be asked to sign in again afterwards.
        </Alert>
      )}
      {!hasDataScope(user) && (
        <Alert kind="warning" title="No data scope">
          Your account is not linked to a PBS, so the system will not show you any data. Ask an administrator to assign one.
        </Alert>
      )}
      <Card title="Account">
        <dl className="grid grid-cols-[10rem_1fr] gap-y-1 text-sm">
          <dt className="font-medium">Email</dt><dd>{user.email}</dd>
          <dt className="font-medium">Roles</dt><dd className="flex gap-1">{user.roles.map((r) => <Badge key={r} tone="info">{r}</Badge>)}</dd>
          <dt className="font-medium">Data scope</dt>
          <dd>{user.scope === "ALL" ? "All PBS organizations" : user.scope === "PBS" ? `PBS #${user.scope_pbs_id ?? "?"} only` : "None"}</dd>
        </dl>
      </Card>
      <ChangePasswordCard />
      {!mustChangePassword(user) && <SessionsCard />}
      <Card title="Permissions">
        <ul className="grid grid-cols-1 gap-1 text-sm sm:grid-cols-2">{[...user.permissions].sort().map((p) => <li key={p}><code>{p}</code></li>)}</ul>
        <p className="mt-2 text-xs text-slate-600">Menus follow these permissions, but the server checks every request independently.</p>
      </Card>
    </div>
  );
}
