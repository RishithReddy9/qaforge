"use client";
import { createContext, ReactNode, useCallback, useContext } from "react";
import { toast as sonner } from "sonner";
import { Toaster } from "@/components/ui/sonner";

type Kind = "success" | "error" | "info";
type Ctx = { toast: (text: string, kind?: Kind, action?: { label: string; run: () => void }) => void };
const ToastCtx = createContext<Ctx>({ toast: () => {} });

/** useToast() keeps its old shape; the toasts themselves are shadcn's Sonner. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const toast = useCallback<Ctx["toast"]>((text, kind = "info", action) => {
    sonner[kind](text, { duration: action ? 12000 : kind === "error" ? 9000 : 4500, action: action && { label: action.label, onClick: action.run } });
  }, []);
  return (
    <ToastCtx.Provider value={{ toast }}>
      {children}
      <Toaster position="bottom-right" visibleToasts={4} />
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);
