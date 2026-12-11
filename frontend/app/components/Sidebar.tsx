"use client";
import { ChevronDown, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { get } from "../lib/api";
import { useAuth, useMay } from "../lib/auth";
import { navActive, NAV_GROUPS, navVisible } from "../lib/nav";
import { useToast } from "../lib/toast";

export default function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const path = usePathname();
  const { me } = useAuth();
  const admin = useMay("admin_actions");
  const [pending, setPending] = useState(0);
  const [cfg, setCfg] = useState<any>(null);
  const [closed, setClosed] = useState<Record<string, boolean>>({});

  useEffect(() => {
    try { setClosed(JSON.parse(localStorage.getItem("qaforge.nav.closed") || "{}")); } catch { /* ignore */ }
  }, []);
  // the number on "My work", and a notice when something new starts waiting
  const { toast } = useToast();
  const seen = useRef<Set<string> | null>(null);
  useEffect(() => {
    const load = () => get("/api/my-work").then((items: any[]) => {
      setPending(items.length);
      const keys = items.map((i) => `${i.kind}-${i.href}`);
      const fresh = seen.current ? items.filter((_, n) => !seen.current!.has(keys[n])) : [];
      if (fresh.length) toast(fresh.length === 1 ? `Waiting for you: ${fresh[0].title.toLowerCase()}, ${fresh[0].detail}` : `${fresh.length} new things are waiting for you`, "info");
      seen.current = new Set(keys);
    }).catch(() => {});
    load();
    get("/api/config").then(setCfg).catch(() => {});
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [toast]);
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
        className={cn("qf-sidebar fixed top-0 left-0 z-50 flex h-screen w-64 shrink-0 flex-col text-sidebar-foreground transition-transform duration-200 lg:sticky lg:w-60",
          open ? "translate-x-0" : "-translate-x-full lg:translate-x-0")}>
        <div className="flex items-start justify-between px-5 pt-6 pb-5">
          <div>
            <div className="font-display text-[1.7rem] leading-none tracking-tight text-sidebar-accent-foreground">
              <span className="font-extralight">QA</span><span className="font-black">Forge</span><span className="text-ember">.</span>
            </div>
            <div className="mt-1.5 font-mono text-[10px] uppercase tracking-[0.18em] text-sidebar-foreground/55">Agentic QA platform</div>
          </div>
          <Button variant="ghost" size="icon-sm" className="text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground lg:hidden" onClick={onClose} aria-label="Close menu"><X /></Button>
        </div>
        <nav className="flex-1 space-y-4 overflow-y-auto px-3 pb-3">
          {NAV_GROUPS.map((g) => {
            const items = g.items.filter((n) => navVisible(n, me));
            if (!items.length) return null;
            const hide = closed[g.id] && !items.some((n) => navActive(n, path));
            const trust = g.id === "admin";
            return (
              <div key={g.id} className={cn(trust && "rounded-xl bg-sidebar-accent/50 p-1.5 ring-1 ring-sidebar-border")}>
                <button onClick={() => toggle(g.id)} aria-expanded={!hide}
                  className={cn("flex w-full items-center justify-between px-2.5 py-1.5 font-mono text-[10px] font-medium uppercase tracking-[0.2em] hover:text-sidebar-accent-foreground",
                    trust ? "text-ember" : "text-sidebar-foreground/50")}>
                  {g.label}<ChevronDown className={cn("size-3 transition-transform", hide && "-rotate-90")} aria-hidden />
                </button>
                {!hide && (
                  <div className="mt-0.5 space-y-0.5">
                    {items.map((n) => {
                      const active = navActive(n, path);
                      const Icon = n.icon;
                      return (
                        <Link key={n.href} href={n.href} title={n.hint} data-tour={n.tour} aria-current={active ? "page" : undefined}
                          className={cn("relative flex items-center gap-3 rounded-lg px-2.5 py-2 text-sm transition-colors",
                            active ? "bg-sidebar-accent font-bold text-sidebar-accent-foreground" : "text-sidebar-foreground/70 hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground")}>
                          {active && <span className="absolute inset-y-1.5 -left-1.5 w-1 rounded-full bg-ember" aria-hidden />}
                          <Icon className="size-4 shrink-0 opacity-90" aria-hidden />
                          <span className="flex-1">{n.label}</span>
                          {n.badge && pending > 0 && <span className="rounded-full bg-ember px-1.5 py-0.5 font-mono text-[10px] font-bold text-sidebar-primary-foreground" aria-label={`${pending} waiting`}>{pending}</span>}
                        </Link>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </nav>
        <div className="space-y-1 border-t border-sidebar-border px-5 py-4 font-mono text-[10.5px] leading-relaxed text-sidebar-foreground/55">
          {cfg ? (
            <>
              <div>Project: <span className="text-sidebar-foreground/90">{cfg.project || "none yet"}</span></div>
              {admin && <div>Models: GenAI Lab {cfg.providers.genailab ? "✓" : "✗"} · Azure {cfg.providers.azure ? "✓" : "✗"} · Groq {cfg.providers.groq ? "✓" : "✗"} · Gemini {cfg.providers.gemini ? "✓" : "✗"}</div>}
              <div>Jira: {cfg.jira_connected ? "connected" : "not connected"}</div>
            </>
          ) : <div>API offline</div>}
        </div>
      </aside>
    </>
  );
}
