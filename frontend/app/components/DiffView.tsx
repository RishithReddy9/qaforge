"use client";
import { Button } from "@/components/ui/button";
import { useState } from "react";

/** Unified-diff viewer. Inline by default, side by side on wide screens when asked. Plain files show added lines. */
export default function DiffView({ diff, path }: { diff: string; path?: string }) {
  const [split, setSplit] = useState(false);
  const lines = (diff || "").split("\n");
  const isDiff = lines.some((l) => l.startsWith("@@") || l.startsWith("+++"));
  const rows = lines.map((l, i) => {
    const kind = !isDiff ? "ctx" : l.startsWith("+++") || l.startsWith("---") || l.startsWith("diff") || l.startsWith("index") ? "meta" : l.startsWith("@@") ? "hunk" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "ctx";
    return { i, l, kind };
  });
  const cls: Record<string, string> = { add: "bg-teal-soft text-teal", del: "bg-rose-soft text-rose", hunk: "bg-primary-soft text-primary", meta: "text-muted-foreground", ctx: "" };
  const adds = rows.filter((r) => r.kind === "add").length, dels = rows.filter((r) => r.kind === "del").length;
  const left = rows.filter((r) => r.kind !== "add" && r.kind !== "meta"), right = rows.filter((r) => r.kind !== "del" && r.kind !== "meta");
  return (
    <div className="border border-border rounded-lg overflow-hidden text-[12px] font-mono">
      <div className="flex items-center justify-between gap-2 px-3 py-1.5 bg-muted border-b border-border text-xs">
        <span className="truncate">{path || "change"} {isDiff && <span className="ml-2"><b className="text-teal">+{adds}</b> <b className="text-rose">−{dels}</b></span>}</span>
        {isDiff && <Button variant="link" size="xs" className="hidden h-auto p-0 lg:inline-flex" onClick={() => setSplit(!split)}>{split ? "Inline" : "Side by side"}</Button>}
      </div>
      {split ? (
        <div className="grid grid-cols-2 max-h-96 overflow-auto divide-x divide-border">
          {[left, right].map((side, n) => <div key={n} className="min-w-0">{side.map((r) => <div key={r.i} className={`px-3 whitespace-pre-wrap break-all ${cls[r.kind]}`}>{r.l || " "}</div>)}</div>)}
        </div>
      ) : (
        <div className="max-h-96 overflow-auto">{rows.map((r) => <div key={r.i} className={`px-3 whitespace-pre-wrap break-all ${cls[r.kind]}`}>{r.l || " "}</div>)}</div>
      )}
    </div>
  );
}
