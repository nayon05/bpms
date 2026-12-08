import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

type Kind = "success" | "error" | "info";
interface ToastItem { id: number; kind: Kind; message: string }
interface ToastApi { push: (kind: Kind, message: string) => void }

const ToastContext = createContext<ToastApi | null>(null);
const styles: Record<Kind, string> = {
  success: "border-green-400 bg-green-50 text-green-900",
  error: "border-red-400 bg-red-50 text-red-900",
  info: "border-blue-400 bg-blue-50 text-blue-900",
};
let nextId = 1;

/** Non-blocking messages. Errors stay longer and are announced assertively. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const dismiss = useCallback((id: number) => setItems((s) => s.filter((t) => t.id !== id)), []);
  const push = useCallback((kind: Kind, message: string) => {
    const id = nextId++;
    setItems((s) => [...s, { id, kind, message }]);
    window.setTimeout(() => dismiss(id), kind === "error" ? 10_000 : 5_000);
  }, [dismiss]);
  const api = useMemo(() => ({ push }), [push]);
  return (
    <ToastContext.Provider value={api}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} role={t.kind === "error" ? "alert" : "status"} className={`pointer-events-auto rounded border px-3 py-2 text-sm shadow ${styles[t.kind]}`}>
            <div className="flex items-start justify-between gap-2">
              <span>{t.message}</span>
              <button aria-label="Dismiss message" className="font-bold" onClick={() => dismiss(t.id)}>×</button>
            </div>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used inside ToastProvider");
  return ctx;
}
