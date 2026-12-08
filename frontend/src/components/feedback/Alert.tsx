import type { ReactNode } from "react";

type Kind = "info" | "warning" | "error" | "success";
const kinds: Record<Kind, string> = {
  info: "border-blue-300 bg-blue-50 text-blue-900",
  warning: "border-amber-300 bg-amber-50 text-amber-900",
  error: "border-red-300 bg-red-50 text-red-900",
  success: "border-green-300 bg-green-50 text-green-900",
};

export function Alert({ kind = "info", title, children }: { kind?: Kind; title?: string; children?: ReactNode }) {
  return (
    <div role={kind === "error" ? "alert" : "status"} className={`rounded border px-3 py-2 text-sm ${kinds[kind]}`}>
      {title && <p className="font-semibold">{title}</p>}
      {children}
    </div>
  );
}

export function WarningList({ warnings }: { warnings: readonly string[] | undefined }) {
  if (!warnings || warnings.length === 0) return null;
  return (
    <Alert kind="warning" title="Please note">
      <ul className="list-disc pl-5">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>
    </Alert>
  );
}
