"use client";
// Sync status for the active workspace (leads and admins): last run, what it fetched, errors, and "Sync now".
import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { fmtDate, send } from "../lib/api";
import { useAuth, useMay } from "../lib/auth";
import { useToast } from "../lib/toast";
import { usePoll } from "../lib/usePoll";
import { Empty, SkeletonRows, Stat } from "./qf";

const COUNTS: [string, string][] = [["issues", "Jira issues"], ["pages", "Confluence pages"], ["test_cases", "Test cases"],
  ["code_files", "Code files"], ["ci_runs", "CI runs"], ["changed_chunks", "Re-indexed"]];

export function SyncPanel() {
  const may = useMay("onboarding_approvers");
  const { me } = useAuth();
  const { toast } = useToast();
  const { data, error, reload } = usePoll<any>(may ? "/api/sync" : null, 4000, () => true);
  const [busy, setBusy] = useState(false);

  if (me && !may) return <Empty>Only a lead or admin can see and start syncs.</Empty>;
  const now = async (full: boolean) => {
    setBusy(true);
    try {
      const r = await send("/api/sync", { full });
      toast(r.detail, r.started ? "success" : "info");
      await reload();
    } catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };
  const last = data?.last;
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <CardTitle>{data ? `Sync · ${data.workspace}` : "Sync"}</CardTitle>
          <CardAction className="flex gap-2">
            <Button size="sm" variant="ghost" disabled={busy || data?.running} onClick={() => now(true)}>Full re-sync</Button>
            <Button size="sm" disabled={busy || data?.running} onClick={() => now(false)}>
              <RefreshCw aria-hidden className={cn(data?.running && "animate-spin")} />{data?.running ? "Syncing…" : "Sync now"}
            </Button>
          </CardAction>
        </CardHeader>
        <CardContent>
          {error && <p className="mb-3 text-sm text-rose">{error}</p>}
          {!data ? <SkeletonRows /> : (
            <>
              <p className="mb-4 text-sm text-muted-foreground">
                {data.interval_minutes ? `Runs automatically every ${data.interval_minutes} minutes.` : "Automatic sync is off (SYNC_INTERVAL_MINUTES=0)."}{" "}
                {data.last_success_at ? `Last successful sync ${fmtDate(data.last_success_at)}.` : "No successful sync yet."}
              </p>
              {last?.errors?.length > 0 && (
                <ul className="mb-4 space-y-1 rounded-lg border border-rose/30 bg-rose-soft px-3 py-2 text-sm text-rose">
                  {last.errors.map((e: string) => <li key={e}>{e}</li>)}
                </ul>
              )}
              {last ? (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                  {COUNTS.map(([k, label]) => <Stat key={k} label={label} value={last.counts?.[k] ?? "—"} />)}
                </div>
              ) : <Empty>This workspace has not been synced yet.</Empty>}
            </>
          )}
        </CardContent>
      </Card>
      {data?.history?.length > 0 && (
        <Card><CardHeader><CardTitle>Recent syncs</CardTitle></CardHeader><CardContent>
          <Table><TableHeader><TableRow><TableHead>Started</TableHead><TableHead>Trigger</TableHead><TableHead>Kind</TableHead><TableHead>Status</TableHead><TableHead>Attempts</TableHead><TableHead>Error</TableHead></TableRow></TableHeader><TableBody>
            {data.history.map((r: any) => (
              <TableRow key={r.id}>
                <TableCell data-label="Started" className="text-xs">{fmtDate(r.started_at)}</TableCell>
                <TableCell data-label="Trigger" className="text-xs">{r.trigger}{r.trigger === "manual" ? ` · ${r.requested_by}` : ""}</TableCell>
                <TableCell data-label="Kind" className="text-xs">{r.full ? "full" : "changes only"}</TableCell>
                <TableCell data-label="Status"><Badge variant={r.status === "ok" ? "teal" : r.status === "running" ? "indigo" : "rose"}>{r.status}</Badge></TableCell>
                <TableCell data-label="Attempts" className="text-xs">{r.attempts || "—"}</TableCell>
                <TableCell data-label="Error" className="max-w-72 truncate text-xs text-muted-foreground" title={r.errors?.join("; ")}>{r.errors?.[0] || "—"}</TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        </CardContent></Card>
      )}
    </div>
  );
}
