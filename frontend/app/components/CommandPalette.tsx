"use client";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ALL_NAV } from "../lib/nav";
import { useTheme } from "../lib/theme";
import { useTour } from "./Tour";

type Item = { id: string; label: string; hint: string; group: string; run: () => void };

export default function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const { me, logout } = useAuth();
  const { dark, setTheme } = useTheme();
  const { start } = useTour();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [stories, setStories] = useState<any[]>([]);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQ(""); setSel(0);
    setTimeout(() => input.current?.focus(), 30);
    get("/api/stories").then(setStories).catch(() => {});
  }, [open]);

  const items = useMemo<Item[]>(() => {
    const go = (href: string) => () => { router.push(href); onClose(); };
    const nav = ALL_NAV.filter((n) => !n.adminOnly || me?.permissions?.manage_users)
      .map((n) => ({ id: n.href, label: n.label, hint: n.hint, group: "Go to", run: go(n.href) }));
    const acts: Item[] = [
      { id: "tour", label: "Take the tour", hint: "A short walkthrough of QAForge", group: "Actions", run: () => { onClose(); start("main"); } },
      { id: "acct", label: "Account and security", hint: "Password, MFA, sessions", group: "Actions", run: go("/account") },
      { id: "theme", label: dark ? "Switch to light mode" : "Switch to dark mode", hint: "Appearance", group: "Actions", run: () => { setTheme(dark ? "light" : "dark"); onClose(); } },
      ...(me?.auth_enabled ? [{ id: "out", label: "Sign out", hint: "End this session", group: "Actions", run: async () => { onClose(); await logout(); router.push("/login"); } }] : []),
    ];
    const st = stories.map((s) => ({ id: s.external_id, label: `${s.external_id} · ${s.title}`, hint: s.status || "Story", group: "Stories", run: go(`/stories/${s.external_id}`) }));
    return [...nav, ...acts, ...st];
  }, [stories, me, dark, router, onClose, setTheme, start, logout]);

  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = items.filter((i) => words.every((w) => `${i.label} ${i.hint}`.toLowerCase().includes(w)));
    return hit.slice(0, 12);
  }, [items, q]);

  useEffect(() => { setSel(0); }, [q]);
  if (!open) return null;

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(shown.length - 1, s + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); shown[sel]?.run(); }
    else if (e.key === "Escape") onClose();
  };

  return (
    <div className="fixed inset-0 z-[70] bg-black/50 qf-fade flex items-start justify-center p-3 pt-[12vh]" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" aria-label="Search and commands" onMouseDown={(e) => e.stopPropagation()} onKeyDown={onKey}
        className="qf-pop w-full max-w-xl bg-white border border-line rounded-2xl shadow-lg overflow-hidden">
        <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search pages, stories and actions…" aria-label="Search"
          className="w-full px-4 py-3.5 text-[15px] outline-none bg-transparent border-b border-line" />
        <ul className="max-h-[50vh] overflow-y-auto py-1.5" role="listbox">
          {shown.length === 0 && <li className="px-4 py-6 text-sm text-muted text-center">Nothing matches “{q}”.</li>}
          {shown.map((i, n) => (
            <li key={i.group + i.id} role="option" aria-selected={n === sel}>
              <button onMouseEnter={() => setSel(n)} onClick={i.run}
                className={`w-full text-left px-4 py-2 flex items-center gap-3 ${n === sel ? "bg-indigo-soft" : ""}`}>
                <span className="text-[10px] uppercase tracking-wider text-muted w-14 shrink-0">{i.group}</span>
                <span className="flex-1 min-w-0"><span className="text-sm text-navy block truncate">{i.label}</span><span className="text-xs text-muted block truncate">{i.hint}</span></span>
              </button>
            </li>
          ))}
        </ul>
        <div className="px-4 py-2 border-t border-line text-[11px] text-muted flex gap-4"><span>↑↓ move</span><span>↵ open</span><span>Esc close</span></div>
      </div>
    </div>
  );
}
