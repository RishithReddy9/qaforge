"use client";
import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";

export type Theme = "light" | "dark" | "system";
const KEY = "qaforge.theme";
const Ctx = createContext<{ theme: Theme; setTheme: (t: Theme) => void; dark: boolean }>({ theme: "system", setTheme: () => {}, dark: false });

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>("system");
  const [dark, setDark] = useState(false);

  const apply = useCallback((t: Theme) => {
    const d = t === "dark" || (t === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.classList.toggle("dark", d);
    setDark(d);
  }, []);

  useEffect(() => {
    let t: Theme = "system";
    try { t = (localStorage.getItem(KEY) as Theme) || "system"; } catch { /* private mode */ }
    setThemeState(t);
    apply(t);
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const on = () => apply((localStorage.getItem(KEY) as Theme) || "system");
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [apply]);

  const setTheme = (t: Theme) => {
    setThemeState(t);
    try { localStorage.setItem(KEY, t); } catch { /* ignore */ }
    apply(t);
  };
  return <Ctx.Provider value={{ theme, setTheme, dark }}>{children}</Ctx.Provider>;
}

export const useTheme = () => useContext(Ctx);

/** Runs before first paint (inline in <head>) so a dark-mode user never sees a white flash. */
export const THEME_BOOT = `try{var t=localStorage.getItem("${KEY}")||"system";if(t==="dark"||(t==="system"&&matchMedia("(prefers-color-scheme: dark)").matches))document.documentElement.classList.add("dark")}catch(e){}`;
