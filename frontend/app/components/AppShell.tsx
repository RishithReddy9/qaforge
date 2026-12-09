"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useRef, useState } from "react";
import { useAuth } from "../lib/auth";
import { useTheme } from "../lib/theme";
import { ToastProvider } from "../lib/toast";
import CommandPalette from "./CommandPalette";
import Sidebar from "./Sidebar";
import { TourProvider, useTour } from "./Tour";

const PUBLIC = ["/login", "/setup"];

function UserMenu() {
  const { me, logout } = useAuth();
  const { theme, setTheme, dark } = useTheme();
  const { start } = useTour();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const on = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", on);
    return () => document.removeEventListener("mousedown", on);
  }, []);
  if (!me) return null;
  const tone = me.role === "admin" ? "bg-rose-soft text-rose" : me.role === "lead" ? "bg-indigo-soft text-indigo" : "bg-teal-soft text-teal";
  const item = "w-full text-left px-3 py-2 text-sm hover:bg-canvas text-ink";
  return (
    <div className="relative" ref={box} data-tour="user-menu">
      <button onClick={() => setOpen(!open)} aria-haspopup="menu" aria-expanded={open} className="flex items-center gap-2 rounded-full border border-line bg-white pl-1 pr-3 py-1 hover:bg-canvas">
        <span className="h-7 w-7 rounded-full bg-indigo text-white grid place-items-center text-xs font-semibold">{(me.display_name || me.username).slice(0, 1).toUpperCase()}</span>
        <span className="hidden sm:block text-sm text-navy max-w-[140px] truncate">{me.display_name || me.username}</span>
        <span className={`text-[10px] font-semibold uppercase rounded-full px-1.5 py-0.5 ${tone}`}>{me.role}</span>
      </button>
      {open && (
        <div role="menu" className="qf-pop absolute right-0 mt-2 w-60 bg-white border border-line rounded-xl shadow-lg overflow-hidden z-50">
          <div className="px-3 py-2.5 border-b border-line"><div className="text-sm font-medium text-navy">{me.display_name || me.username}</div><div className="text-xs text-muted">@{me.username} · {me.role}{me.mfa_enabled ? " · MFA on" : ""}</div></div>
          <button className={item} role="menuitem" onClick={() => { setOpen(false); router.push("/account"); }}>Account and security</button>
          <button className={item} role="menuitem" onClick={() => { setOpen(false); start("main"); }}>Take the tour</button>
          <button className={item} role="menuitem" onClick={() => setTheme(dark ? "light" : "dark")}>{dark ? "Light mode" : "Dark mode"}{theme === "system" ? " (now following system)" : ""}</button>
          {me.auth_enabled && <button className={`${item} text-rose border-t border-line`} role="menuitem" onClick={async () => { await logout(); router.push("/login"); }}>Sign out</button>}
        </div>
      )}
    </div>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const [drawer, setDrawer] = useState(false);
  const [palette, setPalette] = useState(false);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((p) => !p); } };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-[100] focus:bg-white focus:p-2 focus:rounded">Skip to content</a>
      <Sidebar open={drawer} onClose={() => setDrawer(false)} />
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 px-4 sm:px-6 lg:px-8 h-14 bg-canvas/85 backdrop-blur border-b border-line">
          <button className="lg:hidden h-9 w-9 grid place-items-center rounded-lg border border-line bg-white" aria-label="Open menu" onClick={() => setDrawer(true)}>☰</button>
          <button onClick={() => setPalette(true)} className="flex-1 max-w-md flex items-center gap-2 rounded-lg border border-line bg-white px-3 py-1.5 text-sm text-muted hover:border-indigo/50">
            <span aria-hidden>⌕</span><span className="flex-1 text-left truncate">Search or jump to…</span><kbd className="hidden sm:block text-[10px] border border-line rounded px-1.5 py-0.5">Ctrl K</kbd>
          </button>
          <div className="flex-1" />
          <UserMenu />
        </header>
        <main id="main" className="flex-1 min-w-0 px-4 sm:px-6 lg:px-8 py-5 sm:py-7 max-w-[1400px] w-full mx-auto qf-fade">{children}</main>
      </div>
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </div>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const { ready, status, me } = useAuth();
  const path = usePathname();
  const router = useRouter();
  const isPublic = PUBLIC.includes(path);

  useEffect(() => {
    if (!ready || !status) return;
    if (status.needs_setup && path !== "/setup") { router.replace("/setup"); return; }
    if (!status.auth_enabled) { if (isPublic) router.replace("/"); return; }
    if (!me || me.stage !== "active") { if (!isPublic) router.replace(`/login${path && path !== "/" ? `?next=${encodeURIComponent(path)}` : ""}`); return; }
    if (me.must_change_password && path !== "/account") router.replace("/account?force=1");
    else if (isPublic) router.replace("/");
  }, [ready, status, me, path, isPublic, router]);

  if (!ready) return <div className="min-h-screen grid place-items-center"><div className="qf-skeleton h-10 w-40" /></div>;
  if (isPublic) return <ToastProvider>{children}</ToastProvider>;
  if (status?.auth_enabled && (!me || me.stage !== "active")) return <div className="min-h-screen grid place-items-center text-sm text-muted">Redirecting to sign in…</div>;
  return (
    <ToastProvider>
      <TourProvider><Frame>{children}</Frame></TourProvider>
    </ToastProvider>
  );
}
