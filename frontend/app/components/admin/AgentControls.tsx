"use client";
// Safety page: the kill switch and the per-agent daily token budgets.
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { send } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { useToast } from "../../lib/toast";
import { useLoad } from "../../lib/useLoad";
import { Empty, ErrorNote, Meter, Stat, Verdict } from "../qf";

type Agent = { agent: string; description: string; enabled: boolean; daily_token_budget: number | null; tokens_24h: number; over_budget: boolean };
type State = { agents: Agent[]; stopped: number; window_hours: number };

export function AgentControls() {
  const { data, error, load } = useLoad<State>("/api/safety/agents");
  const { me } = useAuth();
  const { toast } = useToast();
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // With sign-in off the permission flags are all false although nothing is enforced. The API still decides.
  const canAct = !!me && (!me.auth_enabled || me.permissions?.admin_actions);

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true); setErr(null);
    try { await fn(); toast(done, "success"); } catch (e: any) { setErr(String(e.message || e)); }
    await load(); setBusy(false);
  };
  const name = (a: string) => a.replace(/_/g, " ");
  const setEnabled = (a: Agent, enabled: boolean) =>
    act(() => send(`/api/admin/agents/${a.agent}`, { enabled }, "PATCH"), `${name(a.agent)} ${enabled ? "resumed" : "stopped"}.`);
  const saveBudget = (a: Agent) => {
    const n = Number(drafts[a.agent] || 0);
    if (!Number.isInteger(n) || n < 0) { setErr("A budget is a whole number of tokens. Leave it empty for no limit."); return; }
    act(async () => {
      await send(`/api/admin/agents/${a.agent}`, { daily_token_budget: n }, "PATCH");
      setDrafts((d) => { const next = { ...d }; delete next[a.agent]; return next; });
    }, n ? `Budget saved for ${name(a.agent)}.` : `Budget removed for ${name(a.agent)}.`);
  };

  const total = data?.agents.length ?? 0;
  const stopped = data?.stopped ?? 0;
  const over = data?.agents.filter((a) => a.over_budget).length ?? 0;
  const allStopped = total > 0 && stopped === total;

  return (
    <div className="space-y-5">
      <ErrorNote error={error || err} />
      {data && (
        <Verdict tone={stopped ? "bad" : over ? "warn" : "ok"} word={allStopped ? "Stopped" : stopped ? `${stopped} stopped` : "Running"}
          aside={<>
            <Stat label="Agents" value={total} />
            <Stat label="Over budget" value={over} tone={over ? "amber" : "teal"} />
            <Button variant="danger" disabled={!canAct || busy || allStopped} onClick={() => setConfirming(true)}>Stop all agents</Button>
            {stopped > 0 && <Button variant="outline" disabled={!canAct || busy} onClick={() => act(() => send("/api/safety/agents/all", { enabled: true }), "All agents resumed.")}>Resume all</Button>}
          </>}>
          Kill switch. A stopped agent makes no model calls and no tool calls.{!canAct && " Only an admin can change this."}
        </Verdict>
      )}

      <Card><CardHeader><CardTitle>Per-agent switch and daily token budget</CardTitle></CardHeader><CardContent>
        {!data ? <Empty>Loading…</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Agent</TableHead><TableHead>State</TableHead><TableHead>Used, last {data.window_hours} h</TableHead><TableHead>Daily budget (tokens)</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {data.agents.map((a) => {
              const saved = a.daily_token_budget ? String(a.daily_token_budget) : "";
              const draft = drafts[a.agent] ?? saved;
              return (
                <TableRow key={a.agent}>
                  <TableCell data-label="Agent" className="py-2 pr-3 text-sm font-semibold" title={a.description}>{name(a.agent)}</TableCell>
                  <TableCell data-label="State" className="pr-3"><Badge variant={!a.enabled ? "rose" : a.over_budget ? "amber" : "teal"}>{!a.enabled ? "stopped" : a.over_budget ? "budget used up" : "running"}</Badge></TableCell>
                  <TableCell data-label="Used" className="min-w-32 pr-3 text-xs">
                    {a.tokens_24h.toLocaleString()}
                    {!!a.daily_token_budget && <Meter value={Math.min(100, (a.tokens_24h / a.daily_token_budget) * 100)} tone={a.over_budget ? "bad" : "ok"} label={`${name(a.agent)} budget used`} />}
                  </TableCell>
                  <TableCell data-label="Daily budget" className="pr-3">
                    <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); saveBudget(a); }}>
                      <Input type="number" min={0} step={1000} className="h-8 w-24 sm:w-32" placeholder="no limit" aria-label={`Daily token budget for ${name(a.agent)}`}
                        value={draft} disabled={!canAct} onChange={(e) => setDrafts({ ...drafts, [a.agent]: e.target.value })} />
                      <Button type="submit" size="sm" variant="outline" disabled={!canAct || busy || draft === saved}>Save</Button>
                    </form>
                  </TableCell>
                  <TableCell data-label="Switch" className="text-right">
                    <Button size="sm" variant={a.enabled ? "outline" : "default"} disabled={!canAct || busy} onClick={() => setEnabled(a, !a.enabled)}>{a.enabled ? "Stop" : "Resume"}</Button>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody></Table>
        )}
        <p className="mt-3 text-xs text-muted-foreground">Budgets count input plus output tokens over a rolling window. Leave a budget empty for no limit. Every change is written to the audit log.</p>
      </CardContent></Card>

      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Stop all {total} agents?</DialogTitle>
            <DialogDescription>Runs that need an agent will fail until you resume. Nothing is deleted.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirming(false)}>Cancel</Button>
            <Button variant="danger" onClick={() => { setConfirming(false); act(() => send("/api/safety/agents/all", { enabled: false }), "All agents stopped."); }}>Stop all agents</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
