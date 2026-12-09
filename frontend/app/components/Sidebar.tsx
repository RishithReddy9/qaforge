"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { NAV_GROUPS } from "../lib/nav";

export default function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const path = usePathname();
  const { me } = useAuth();
  const [pending, setPending] = useState(0);
  const [cfg, setCfg] = useState<any>(null);
  const [closed, setClosed] = useState<Record<string, boolean>>({});

  useEffect(() => {
    try { setClosed(JSON.parse(localStorage.getItem("qaforge.nav.closed") || "{}")); } catch { /* ignore */ }
  }, []);
  useEffect(() => {
    const load = () => get("/api/approvals").then((a: any[]) => setPending(a.length)).catch(() => {});
    load();
    get("/api/config").then(setCfg).catch(() => {});
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => { onClose(); /* close the drawer after navigating */ }, [path]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (id: string) => setClosed((c) => {
    const n = { ...c, [id]: !c[id] };
    try { localStorage.setItem("qaforge.nav.closed", JSON.stringify(n)); } catch { /* ignore */ }
    return n;
  });

  return (
    <>
      {open && <div className="fixed inset-0 z-40 bg-black/50 lg:hidden qf-fade" onClick={onClose} aria-hidden />}
      <aside data-tour="sidebar" aria-label="Main"
        className={`fixed lg:sticky top-0 left-0 z-50 h-screen w-64 lg:w-60 shrink-0 bg-navy text-white flex flex-col transition-transform duration-200
                    ${open ? "translate-x-0" : "-translate-x-full lg:translate-x-0"}`}>
        <div className="px-5 py-5 flex items-start justify-between">
          <div>
            <div className="text-xl font-bold tracking-tight">QA<span className="text-[#26c2ae]">Forge</span></div>
            <div className="text-[11px] text-white/50 mt-0.5">Agentic QA platform</div>
          </div>
          <button className="lg:hidden text-white/70 text-2xl leading-none" onClick={onClose} aria-label="Close menu">×</button>
        </div>
        <nav className="flex-1 overflow-y-auto px-3 pb-3 space-y-3">
          {NAV_GROUPS.map((g) => {
            const items = g.items.filter((n) => !n.adminOnly || me?.permissions?.manage_users);
            if (!items.length) return null;
            const hide = closed[g.id] && !items.some((n) => (n.href === "/" ? path === "/" : path.startsWith(n.href)));
            return (
              <div key={g.id}>
                <button onClick={() => toggle(g.id)} aria-expanded={!hide}
                  className="w-full flex items-center justify-between px-3 py-1 text-[10px] font-semibold uppercase tracking-widest text-white/40 hover:text-white/70">
                  {g.label}<span className={`transition-transform ${hide ? "-rotate-90" : ""}`} aria-hidden>▾</span>
                </button>
                {!hide && (
                  <div className="mt-0.5 space-y-0.5">
                    {items.map((n) => {
                      const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
                      return (
                        <Link key={n.href} href={n.href} title={n.hint} data-tour={n.tour} aria-current={active ? "page" : undefined}
                          className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${active ? "bg-white/12 text-white" : "text-white/70 hover:bg-white/5 hover:text-white"}`}>
                          <span className="w-4 text-center opacity-80" aria-hidden>{n.icon}</span>
                          <span className="flex-1">{n.label}</span>
                          {n.badge && pending > 0 && <span className="text-[10px] font-semibold bg-amber text-white rounded-full px-1.5 py-0.5" aria-label={`${pending} waiting`}>{pending}</span>}
                        </Link>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </nav>
        <div className="px-5 py-4 text-[11px] text-white/50 space-y-1 border-t border-white/10">
          {cfg ? (
            <>
              <div>Project: <span className="text-white/80">{cfg.project}</span></div>
              <div>LLM: <span className={cfg.llm_mode === "mock" ? "text-amber-300" : "text-[#26c2ae]"}>{cfg.llm_mode}</span>
                {cfg.llm_mode === "live" && <> · GenAI Lab {cfg.providers.genailab ? "✓" : "✗"} · Groq {cfg.providers.groq ? "✓" : "✗"} · Gemini {cfg.providers.gemini ? "✓" : "✗"}</>}
              </div>
              <div>Jira: {cfg.atlassian_mode}</div>
            </>
          ) : <div>API offline</div>}
        </div>
      </aside>
    </>
  );
}
