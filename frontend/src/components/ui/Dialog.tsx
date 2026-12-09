import { useEffect, useId, useRef, type ReactNode } from "react";

/** Accessible modal built on the native <dialog> element (focus trapping and Esc handled by the browser). */
export function Dialog({ open, title, onClose, children, wide = false }: { open: boolean; title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();   // unique per dialog: several dialogs can be mounted on one page
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) el.showModal();
    if (!open && el.open) el.close();
  }, [open]);
  return (
    <dialog ref={ref} aria-labelledby={titleId} onClose={onClose} className={`w-full ${wide ? "max-w-4xl" : "max-w-lg"} rounded-lg p-0 shadow-xl backdrop:bg-black/40`}>
      <div className="p-4">
        <h2 id={titleId} className="mb-3 text-lg font-semibold">{title}</h2>
        {open && children}
      </div>
    </dialog>
  );
}
