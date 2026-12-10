"use client";
// The workspace this browser is looking at. The server checks membership on every request; this only picks among the allowed ones.
import { Check, ChevronsUpDown, Layers } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { get, getWorkspace, setWorkspace } from "../lib/api";

type Ws = { key: string; name: string };

export default function WorkspaceSwitcher() {
  const [list, setList] = useState<Ws[] | null>(null);
  const [active, setActive] = useState("");

  useEffect(() => {
    get("/api/workspaces").then((r) => {
      setList(r.workspaces);
      const stored = getWorkspace();
      if (stored && !r.workspaces.some((w: Ws) => w.key === stored)) {
        // the remembered workspace is gone, or this person is no longer a member
        setWorkspace("");
        window.location.reload();
        return;
      }
      setActive(stored || r.active || "");
    }).catch(() => setList([]));
  }, []);

  if (!list) return null;
  if (!list.length) return <span className="text-xs font-semibold text-amber">No workspace yet</span>;
  const current = list.find((w) => w.key === active) || list[0];
  const pick = (key: string) => {
    if (key === current.key) return;
    setWorkspace(key);
    window.location.assign("/"); // every page re-reads its data for the new workspace
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="outline" className="h-9 max-w-56 shrink-0 gap-1.5 bg-card px-2 sm:gap-2 sm:px-3" aria-label={`Workspace: ${current.name}. Switch workspace`} />}>
        <Layers aria-hidden className="hidden text-ember-ink sm:block" />
        <span className="font-mono text-xs font-bold">{current.key}</span>
        <span className="hidden truncate font-normal text-muted-foreground md:inline">{current.name}</span>
        {list.length > 1 && <ChevronsUpDown aria-hidden className="text-muted-foreground" />}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={8} className="w-64">
        {list.map((w) => (
          <DropdownMenuItem key={w.key} className="gap-2 px-2 py-1.5" onClick={() => pick(w.key)}>
            <span className="w-14 shrink-0 font-mono text-xs font-bold">{w.key}</span>
            <span className="flex-1 truncate">{w.name}</span>
            {w.key === current.key && <Check aria-label="current" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
