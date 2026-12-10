"use client";
// Change control: read the diff, see the eval evidence, write why, then approve or reject. One change at a time.
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { fmtDate, get, send } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { useToast } from "../../lib/toast";
import { useLoad } from "../../lib/useLoad";
import { Empty, ErrorNote, SkeletonRows } from "../qf";

const MIN_REASON = 10;
const kind = (k: string) => k.replace(/_/g, " ");

function Evidence({ ev }: { ev: any }) {
  if (!ev?.eval_ts) return <Badge variant="amber">no eval run</Badge>;
  if (ev.ran_after_change === false) return <Badge variant="amber">not evaluated since the change</Badge>;
  return <Badge variant={ev.all_passed ? "teal" : "rose"}>{ev.passed}/{ev.total} evals pass</Badge>;
}

function DiffBlock({ text }: { text: string }) {
  if (!text) return <p className="text-sm text-muted-foreground">No textual difference.</p>;
  return (
    <pre className="max-h-96 overflow-auto rounded-lg border bg-muted p-3 font-mono text-[11px] leading-relaxed">
      {text.split("\n").map((line, i) => (
        <span key={i} className={cn("block", line.startsWith("+") && !line.startsWith("+++") && "bg-teal-soft text-teal", line.startsWith("-") && !line.startsWith("---") && "bg-rose-soft text-rose", line.startsWith("@@") && "text-muted-foreground")}>{line || " "}</span>
      ))}
    </pre>
  );
}

export function Changes({ onChanged }: { onChanged: () => void }) {
  const changes = useLoad<any[]>("/api/governance/changes");
  const registry = useLoad<any[]>("/api/governance/registry");
  const { me } = useAuth();
  const { toast } = useToast();
  const [selected, setSelected] = useState("");
  const [diff, setDiff] = useState<any>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // With sign-in off the permission flags are all false although nothing is enforced. The API still decides.
  const canDecide = !!me && (!me.auth_enabled || !!me.permissions?.governance_approvers);

  const pending = (changes.data || []).filter((c) => c.status === "pending");
  const decided = (changes.data || []).filter((c) => c.status !== "pending").slice(0, 25);
  const reload = () => { changes.load(); registry.load(); onChanged(); };

  const open = async (id: string) => {
    setSelected(id); setDiff(null); setReason(""); setError(null);
    try { setDiff(await get(`/api/governance/changes/${id}`)); } catch (e: any) { setError(e.message); }
  };
  const decide = async (approve: boolean) => {
    setBusy(true); setError(null);
    try {
      await send(`/api/governance/changes/${selected}/decision`, { approve, note: reason.trim() });
      toast(approve ? "Change approved." : "Change rejected.", "success");
      setSelected(""); setDiff(null); setReason("");
      reload();
    } catch (e: any) { setError(e.message); }
    setBusy(false);
  };
  const rescan = async () => { try { await send("/api/governance/registry/sync"); reload(); } catch (e: any) { toast(e.message, "error"); } };

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader><CardTitle>{`Waiting for approval (${pending.length})`}</CardTitle><CardAction><Button variant="outline" size="sm" onClick={rescan}>Re-scan files</Button></CardAction></CardHeader>
        <CardContent>
          {!changes.data ? <SkeletonRows /> : !pending.length ? <Empty>Every prompt, model, tool and policy file matches its approved version.</Empty> : (
            <div className="grid gap-4 lg:grid-cols-[18rem_minmax(0,1fr)]">
              <ul className="max-h-[36rem] space-y-1.5 overflow-auto">
                {pending.map((c) => (
                  <li key={c.id}>
                    <button type="button" aria-current={selected === c.id} onClick={() => open(c.id)}
                      className={cn("w-full rounded-lg border px-3 py-2 text-left transition-colors hover:bg-muted", selected === c.id && "border-primary bg-primary-soft")}>
                      <span className="block break-all font-mono text-xs font-semibold text-heading">{c.name}</span>
                      <span className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">{kind(c.kind)} · {fmtDate(c.ts)}</span>
                      <span className="mt-1 block"><Evidence ev={c.evidence} /></span>
                    </button>
                  </li>
                ))}
              </ul>
              <div className="min-w-0 space-y-3">
                {!selected ? <Empty>Choose a change to read what is different.</Empty> : !diff ? (error ? <ErrorNote error={error} /> : <SkeletonRows />) : (
                  <>
                    <div className="flex flex-wrap items-center gap-2"><b className="break-all font-mono text-sm">{diff.name}</b><Badge variant="gray">{kind(diff.kind)}</Badge><Evidence ev={diff.evidence} /></div>
                    <DiffBlock text={diff.diff} />
                    {diff.evidence?.failing?.length > 0 && <p className="text-xs text-rose">Failing evals: {diff.evidence.failing.join(", ")}</p>}
                    <fieldset disabled={!canDecide || busy} className="qf-decide space-y-2">
                      <Textarea aria-label="Why are you approving or rejecting this change?" rows={2} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)}
                        placeholder="Why? This is recorded in the audit log (required, at least 10 characters)." />
                      <div className="flex flex-wrap items-center gap-2">
                        <Button disabled={reason.trim().length < MIN_REASON} onClick={() => decide(true)}>Approve change</Button>
                        <Button variant="danger" disabled={reason.trim().length < MIN_REASON} onClick={() => decide(false)}>Reject</Button>
                        {!canDecide && <span className="text-xs text-muted-foreground">Only a lead or admin can decide.</span>}
                      </div>
                    </fieldset>
                    {error && <p className="rounded-lg bg-rose-soft px-3 py-2 text-sm text-rose" role="alert">{error}</p>}
                  </>
                )}
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      <Card><CardHeader><CardTitle>Decision history</CardTitle></CardHeader><CardContent>
        {!decided.length ? <Empty>No change has been decided yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>What</TableHead><TableHead>Decision</TableHead><TableHead>By</TableHead><TableHead>Reason</TableHead><TableHead>Evals then</TableHead></TableRow></TableHeader><TableBody>
            {decided.map((c) => (
              <TableRow key={c.id} className="align-top">
                <TableCell data-label="When" className="text-xs text-muted-foreground">{fmtDate(c.decided_at)}</TableCell>
                <TableCell data-label="What" className="break-all font-mono text-xs">{c.name}</TableCell>
                <TableCell data-label="Decision"><Badge variant={c.status === "approved" ? "teal" : c.status === "rejected" ? "rose" : "gray"}>{c.status}</Badge></TableCell>
                <TableCell data-label="By" className="text-xs">{c.decided_by}</TableCell>
                <TableCell data-label="Reason" className="max-w-sm whitespace-normal text-xs">{c.note || "—"}</TableCell>
                <TableCell data-label="Evals then"><Evidence ev={c.evidence} /></TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>

      <Card><CardHeader><CardTitle>What is under change control</CardTitle></CardHeader><CardContent>
        <details>
          <summary className="cursor-pointer text-sm text-muted-foreground">{registry.data?.length ?? 0} files: prompts, agent specs, models, tools, policy, eval thresholds and golden sets</summary>
          <Table><TableHeader><TableRow><TableHead>Kind</TableHead><TableHead>Name</TableHead><TableHead>Version</TableHead><TableHead>Fingerprint</TableHead><TableHead>State</TableHead></TableRow></TableHeader><TableBody>
            {(registry.data || []).map((i) => (
              <TableRow key={i.id}><TableCell data-label="Kind" className="text-xs">{kind(i.kind)}</TableCell><TableCell data-label="Name" className="break-all font-mono text-xs">{i.name}</TableCell><TableCell data-label="Version" className="text-xs">v{i.version}</TableCell>
                <TableCell data-label="Fingerprint" className="font-mono text-xs text-muted-foreground">{i.hash}</TableCell><TableCell data-label="State"><Badge variant={i.approved ? "teal" : "amber"}>{i.approved ? "approved" : "changed"}</Badge></TableCell></TableRow>
            ))}
          </TableBody></Table>
        </details>
      </CardContent></Card>
    </div>
  );
}
