"use client";
import { createContext, ReactNode, useCallback, useContext, useRef, useState } from "react";

type Toast = { id: number; kind: "success" | "error" | "info"; text: string; action?: { label: string; run: () => void } };
type Ctx = { toast: (text: string, kind?: Toast["kind"], action?: Toast["action"]) => void };
const ToastCtx = createContext<Ctx>({ toast: () => {} });

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const n = useRef(0);
  const dismiss = (id: number) => setItems((l) => l.filter((t) => t.id !== id));
  const toast = useCallback((text: string, kind: Toast["kind"] = "info", action?: Toast["action"]) => {
    const id = ++n.current;
    setItems((l) => [...l.slice(-3), { id, kind, text, action }]);
    setTimeout(() => dismiss(id), action ? 12000 : kind === "error" ? 9000 : 4500);
  }, []);
  const tone = { success: "border-teal/40", error: "border-rose/50", info: "border-indigo/40" };
  const icon = { success: "✓", error: "!", info: "i" };
  const iconTone = { success: "bg-teal-soft text-teal", error: "bg-rose-soft text-rose", info: "bg-indigo-soft text-indigo" };
  return (
    <ToastCtx.Provider value={{ toast }}>
      {children}
      <div className="fixed z-[80] bottom-4 right-4 left-4 sm:left-auto sm:w-96 space-y-2 pointer-events-none" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} role="status" className={`qf-pop pointer-events-auto bg-white border ${tone[t.kind]} rounded-xl shadow-lg px-3.5 py-3 flex items-start gap-3`}>
            <span className={`mt-0.5 h-5 w-5 shrink-0 rounded-full text-xs font-bold grid place-items-center ${iconTone[t.kind]}`}>{icon[t.kind]}</span>
            <div className="flex-1 text-sm text-ink">
              {t.text}
              {t.action && <button className="ml-2 font-medium text-indigo underline" onClick={() => { t.action!.run(); dismiss(t.id); }}>{t.action.label}</button>}
            </div>
            <button aria-label="Dismiss" className="text-muted hover:text-ink leading-none text-lg" onClick={() => dismiss(t.id)}>×</button>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);
