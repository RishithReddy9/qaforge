"use client";
import { Button } from "@/components/ui/button";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useContext, useEffect, useState } from "react";
import { fmtDate } from "../lib/api";
import { APPROVAL_POLL_MS, PendingApprovals, type Approval } from "../lib/approvals";
import { ActiveRuns, terminateAllRuns, terminateRun } from "../lib/runs";
import { useToast } from "../lib/toast";
import { usePoll } from "../lib/usePoll";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, PageHeader, SkeletonRows, Stat, Status, Verdict } from "../components/qf";

const GATE_HELP: Record<string, string> = {
  clarify: "Answer the PO questions",
  review: "Approve / edit / reject test cases",
  automation: "Review generated scripts",
  bug: "Approve bug before filing in Jira",
  heal: "Approve self-healing fix",
  publish_pr: "Approve pushing the branch and opening the pull request",
  low_confidence: "Confirm why the test failed",
  analysis_comment: "Approve the comment before it is posted in Jira",
  quarantine: "Approve setting this test aside (changes the repository)",
};

export default function ReviewQueue() {
  const [status, setStatus] = useState("pending");
  const pending = useContext(PendingApprovals);
  const { reload: reloadActiveRuns } = useContext(ActiveRuns);
  const { toast } = useToast();
  const [busy, setBusy] = useState(false);
  const history = usePoll<Approval[]>(status === "all" ? "/api/approvals?status=all" : null, APPROVAL_POLL_MS, () => !document.hidden);
  const { data: raw, error } = status === "all" ? history : pending;
  const data = status === "for me" ? raw?.filter((a) => a.can_decide) : raw;
  const waitingList = (data || []).filter((a) => a.status === "pending");
  const router = useRouter();
  const [cur, setCur] = useState(0);
  const refresh = () => { reloadActiveRuns(); pending.reload?.(); history.reload?.(); };
  const stopOne = async (runId: string) => {
    setBusy(true);
    try { await terminateRun(runId); toast("Run terminated.", "success"); refresh(); }
    catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };
  const stopAll = async () => {
    if (!confirm(`Terminate all active runs for these pending approvals?`)) return;
    setBusy(true);
    try { const r = await terminateAllRuns(); toast(`Terminated ${r.terminated} run${r.terminated === 1 ? "" : "s"}.`, "success"); refresh(); }
    catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };
  // J/K move, Enter or A/R open the item (approving happens on the run page, where the evidence is)
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (/INPUT|TEXTAREA|SELECT/.test(t.tagName) || e.ctrlKey || e.metaKey || !data?.length) return;
      if (e.key === "j") setCur((c) => Math.min(data.length - 1, c + 1));
      else if (e.key === "k") setCur((c) => Math.max(0, c - 1));
      else if (["Enter", "a", "r"].includes(e.key)) router.push(`/runs/${data[Math.min(cur, data.length - 1)].run_id}${e.key === "r" ? "#reject" : ""}`);
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [data, cur, router]);
  return (
    <div>
      <PageHeader title="Approvals" kicker="Waiting for a person">
        {waitingList.length > 1 && <Button variant="danger" disabled={busy} onClick={stopAll}>Terminate all pending</Button>}
        {["pending", "for me", "all"].map((s) => (
          <Button key={s} variant={status === s ? "default" : "outline"} aria-pressed={status === s} onClick={() => setStatus(s)}>{s}</Button>
        ))}
      </PageHeader>
      <ErrorNote error={error} />
      {data && (() => {
        const waiting = data.filter((a) => a.status === "pending");
        const mine = waiting.filter((a) => a.can_decide !== false).length;
        return (
          <Verdict tone={waiting.length ? "warn" : "ok"} word={waiting.length ? `${waiting.length} waiting` : "All clear"}
            aside={waiting.length > 0 && <Stat label="You can decide" value={mine} tone={mine ? "amber" : "navy"} hint="the rest need a lead or admin" />}>
            {waiting.length ? "Work is paused here. Nothing is published, filed or changed until a person decides." : "Work pauses here before anything is published, filed or changed. Nothing is waiting."}
          </Verdict>
        );
      })()}
      <Card data-tour="review-list"><CardContent>
        {!data && !error ? <SkeletonRows rows={4} /> : !data?.length ? <Empty>Nothing waiting. Work pauses here before anything is published, filed or changed.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Type</TableHead><TableHead>What</TableHead><TableHead>Subject</TableHead><TableHead>Status</TableHead><TableHead>Created</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {data.map((a) => (
              <TableRow key={a.id} className={data.indexOf(a) === cur ? "bg-primary-soft/60" : ""} onMouseEnter={() => setCur(data.indexOf(a))}>
                <TableCell className="py-2.5 pr-3"><Badge variant="amber">{a.gate.replace(/_/g, " ").replace("low confidence", "cause")}</Badge></TableCell>
                <TableCell className="pr-3"><div className="text-heading">{a.title}</div><div className="text-xs text-muted-foreground">{GATE_HELP[a.gate]}</div>{a.request && a.status === "pending" && <div className="mt-1"><Badge variant="indigo">{a.request.by} asked a lead{a.request.note ? `: ${a.request.note}` : ""}</Badge></div>}{a.status === "pending" && a.can_decide === false && !a.request && <div className="mt-1 text-xs text-amber">Needs a lead or admin</div>}</TableCell>
                <TableCell className="pr-3 text-xs">{a.subject}</TableCell>
                <TableCell className="pr-3"><Status s={a.status} /></TableCell>
                <TableCell className="pr-3 text-xs text-muted-foreground">{fmtDate(a.created_at)}</TableCell>
                <TableCell><div className="flex flex-wrap items-center gap-2"><Link className="text-primary text-sm font-medium" href={`/runs/${a.run_id}`}>{a.status === "pending" ? (a.can_decide === false ? "Open →" : "Review →") : "Open →"}</Link>{a.status === "pending" && <Button size="xs" variant="danger" disabled={busy} onClick={() => stopOne(a.run_id)}>Terminate</Button>}</div></TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
      <p className="text-xs text-muted-foreground mt-3 hidden sm:block">Keyboard: <kbd className="border border-border rounded px-1">J</kbd> / <kbd className="border border-border rounded px-1">K</kbd> move, <kbd className="border border-border rounded px-1">Enter</kbd> or <kbd className="border border-border rounded px-1">A</kbd> open to approve, <kbd className="border border-border rounded px-1">R</kbd> open to reject. You always see the evidence first.</p>
    </div>
  );
}
