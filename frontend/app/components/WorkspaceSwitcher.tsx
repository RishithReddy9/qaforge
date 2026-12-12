"use client";
// The workspace this browser is looking at. The server checks membership on every request; this only picks among the allowed ones.
import { Check, ChevronsUpDown, Layers } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { setWorkspace } from "../lib/api";

export type WorkspaceChoice = { key: string; name: string; configured: boolean };

export default function WorkspaceSwitcher({ list, active }: { list: WorkspaceChoice[]; active: string | null }) {
  const available = list.filter((w) => w.configured);
  if (!available.length) return <span className="text-xs font-semibold text-amber">No configured workspace</span>;
  const current = available.find((w) => w.key === active);
  const pick = (key: string) => {
    if (key === current?.key) return;
    setWorkspace(key);
    window.location.assign("/"); // every page re-reads its data for the new workspace
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="outline" className="h-9 max-w-56 shrink-0 gap-1.5 bg-card px-2 sm:gap-2 sm:px-3" aria-label={current ? `Workspace: ${current.name}. Switch workspace` : "Choose a workspace"} />}>
        <Layers aria-hidden className="hidden text-ember-ink sm:block" />
        <span className="font-mono text-xs font-bold">{current?.key || "Choose a workspace"}</span>
        {current && <span className="hidden truncate font-normal text-muted-foreground md:inline">{current.name}</span>}
        <ChevronsUpDown aria-hidden className="text-muted-foreground" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={8} className="w-64">
        {available.map((w) => (
          <DropdownMenuItem key={w.key} className="gap-2 px-2 py-1.5" onClick={() => pick(w.key)}>
            <span className="w-14 shrink-0 font-mono text-xs font-bold">{w.key}</span>
            <span className="flex-1 truncate">{w.name}</span>
            {w.key === current?.key && <Check aria-label="current" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
