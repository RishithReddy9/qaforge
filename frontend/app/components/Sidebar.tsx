"use client";
import { ChevronDown, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useAuth } from "../lib/auth";
import { NAV_GROUPS, navVisible } from "../lib/nav";

export default function Sidebar({ open, onClose, pending }: { open: boolean; onClose: () => void; pending: number }) {
  const path = usePathname();
  const { me } = useAuth();
  const [closed, setClosed] = useState<Record<string, boolean>>({});

  useEffect(() => {
    try { setClosed(JSON.parse(localStorage.getItem("qaforge.nav.closed") || "{}")); } catch { /* ignore */ }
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
        className={cn("qf-sidebar fixed top-0 left-0 z-50 flex h-screen w-64 shrink-0 flex-col text-sidebar-foreground transition-transform duration-200 lg:sticky lg:w-60",
          open ? "translate-x-0" : "-translate-x-full lg:translate-x-0")}>
        <div className="flex items-start justify-between px-5 pt-6 pb-5">
          <div>
            <div className="font-display text-[1.7rem] leading-none tracking-tight text-sidebar-accent-foreground">
              <span className="font-extralight">QA</span><span className="font-black">Forge</span><span className="text-ember">.</span>
            </div>
            <div className="mt-1.5 font-mono text-[10px] uppercase tracking-[0.18em] text-sidebar-foreground/55">Testing workspace</div>
          </div>
          <Button variant="ghost" size="icon-sm" className="text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground lg:hidden" onClick={onClose} aria-label="Close menu"><X /></Button>
        </div>
        <nav className="flex-1 space-y-4 overflow-y-auto px-3 pb-3">
          {NAV_GROUPS.map((g) => {
            const items = g.items.filter((n) => navVisible(n, me));
            if (!items.length) return null;
            const hide = closed[g.id] && !items.some((n) => (n.href === "/" ? path === "/" : path.startsWith(n.href)));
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
                      const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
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
      </aside>
    </>
  );
}
