"use client";
import { useRouter } from "next/navigation";
import { useContext, useEffect, useMemo, useState } from "react";
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ALL_NAV, navVisible } from "../lib/nav";
import { ActiveRuns, workflowLabel } from "../lib/runs";
import { useTheme } from "../lib/theme";
import { useTour } from "./Tour";

type Item = { id: string; label: string; hint: string; group: string; run: () => void };

/** Ctrl+K palette (shadcn Command). Filtering is ours (every word must match label or hint), not cmdk's fuzzy matcher. */
export default function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const { me, logout } = useAuth();
  const { dark, setTheme } = useTheme();
  const { start } = useTour();
  const { data: activeRuns } = useContext(ActiveRuns);
  const [q, setQ] = useState("");
  const [stories, setStories] = useState<any[]>([]);

  useEffect(() => {
    if (!open) return;
    setQ("");
    get("/api/stories").then(setStories).catch(() => {});
  }, [open]);

  const items = useMemo<Item[]>(() => {
    const go = (href: string) => () => { router.push(href); onClose(); };
    const nav = ALL_NAV.filter((n) => navVisible(n, me))
      .map((n) => ({ id: n.href, label: n.label, hint: n.hint, group: "Go to", run: go(n.href) }));
    const acts: Item[] = [
      { id: "tour", label: "Take the tour", hint: "A short walkthrough of QAForge", group: "Actions", run: () => { onClose(); start("main"); } },
      { id: "approvals", label: "Approvals", hint: "Everything waiting for a person", group: "Actions", run: go("/review") },
      { id: "cycles", label: "Test cycles", hint: "Cases, results and sign-off for a release", group: "Actions", run: go("/cycles") },
      { id: "acct", label: "Account and security", hint: "Password, MFA, sessions", group: "Actions", run: go("/account") },
      { id: "theme", label: dark ? "Switch to light mode" : "Switch to dark mode", hint: "Appearance", group: "Actions", run: () => { setTheme(dark ? "light" : "dark"); onClose(); } },
      ...(me?.auth_enabled ? [{ id: "out", label: "Sign out", hint: "End this session", group: "Actions", run: async () => { onClose(); await logout(); router.push("/login"); } }] : []),
    ];
    const st = stories.map((s) => ({ id: s.external_id, label: `${s.external_id} · ${s.title}`, hint: s.status || "Story", group: "Stories", run: go(`/stories/${s.external_id}`) }));
    const live = (activeRuns || []).map((r) => ({ id: r.id, label: `${r.subject} · ${workflowLabel(r.workflow)}`, hint: r.status === "waiting_approval" ? "Waiting for approval" : `Running: ${r.current_step || "working"}`, group: "Running now", run: go(`/runs/${r.id}`) }));
    return [...live, ...nav, ...acts, ...st];
  }, [activeRuns, stories, me, dark, router, onClose, setTheme, start, logout]);

  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((i) => words.every((w) => `${i.label} ${i.hint}`.toLowerCase().includes(w))).slice(0, 12);
  }, [items, q]);
  const groups = [...new Set(shown.map((i) => i.group))];

  return (
    <CommandDialog open={open} onOpenChange={(o) => { if (!o) onClose(); }} title="Search and commands" description="Jump to a page, a story or an action"
      className="top-[14vh] max-w-xl sm:max-w-xl">
      <Command shouldFilter={false} loop>
        <CommandInput value={q} onValueChange={setQ} placeholder="Search pages, stories and actions…" aria-label="Search" />
        <CommandList className="max-h-[50vh]">
          <CommandEmpty>Nothing matches “{q}”.</CommandEmpty>
          {groups.map((g) => (
            <CommandGroup key={g} heading={g}>
              {shown.filter((i) => i.group === g).map((i) => (
                <CommandItem key={i.group + i.id} value={i.group + i.id} onSelect={i.run} className="items-start">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold text-heading">{i.label}</span>
                    <span className="block truncate text-xs text-muted-foreground">{i.hint}</span>
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          ))}
        </CommandList>
        <div className="flex gap-4 border-t px-3 py-2 font-mono text-[10px] text-muted-foreground"><span>↑↓ move</span><span>↵ open</span><span>Esc close</span></div>
      </Command>
    </CommandDialog>
  );
}
