import { Link } from "react-router-dom";
import { Alert } from "./Alert";

export function NotFound() {
  return (
    <Alert kind="warning" title="Page not found">
      <p>That page does not exist. <Link className="underline" to="/">Go to your home page</Link>.</p>
    </Alert>
  );
}

export function PlaceholderPage({ title }: { title: string }) {
  return (
    <div className="max-w-2xl space-y-2">
      <h1 className="text-xl font-semibold">{title}</h1>
      <Alert kind="info" title="Not built yet">
        This screen is planned but not implemented. See <code>docs/frontend_implementation_plan.md</code> for the stage that delivers it.
      </Alert>
    </div>
  );
}
