"use client";
import Link from "next/link";
import { use, useContext, useState } from "react";
import { useRouter } from "next/navigation";
import { cn } from "@/lib/utils";
import { currentUser, fmtDate, send } from "../../lib/api";
import { PendingApprovals } from "../../lib/approvals";
import { ActiveRuns, terminateRun, workflowLabel } from "../../lib/runs";
import Assumptions from "./Assumptions";
import { StoryPath } from "../../components/StoryPath";
import { useMay } from "../../lib/auth";
import { AutomateButton, AutomationBadge } from "../../components/Automation";
import { useToast } from "../../lib/toast";
import { usePoll } from "../../lib/usePoll";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, PageHeader, Status } from "../../components/qf";

export default function StoryWorkspace({ params }: { params: Promise<{ key: string }> }) {
  const { key } = use(params);
  const router = useRouter();
  const { data, error, reload } = usePoll<any>(`/api/stories/${key}`, 4000, () => true);
  const { data: cov } = usePoll<any>(`/api/coverage/${key}`, 5000, () => true);
  const { data: library } = usePoll<any>("/api/tests", 8000, () => true);
  const [busy, setBusy] = useState(false);
  const [terminating, setTerminating] = useState(false);
  const { toast } = useToast();
  const { reload: reloadActiveRuns } = useContext(ActiveRuns);
  const { reload: reloadApprovals } = useContext(PendingApprovals);
  const admin = useMay("admin_actions");

  const start = async () => {
    setBusy(true);
    try {
      const r = await send(`/api/stories/${key}/generate`, { user: currentUser() });
      reloadActiveRuns();
      router.push(`/runs/${r.run_id}`);
    } catch (e: any) { toast(e.message, "error"); setBusy(false); }
  };

  const stopRun = async (runId: string) => {
    setTerminating(true);
    try {
      await terminateRun(runId);
      toast("Run terminated.", "success");
      await reload();
      reloadActiveRuns();
      reloadApprovals?.();
    } catch (e: any) { toast(e.message, "error"); } finally { setTerminating(false); }
  };

  const issue = data?.issue;
  const req = data?.requirement;
  const mine: any[] = (library?.cases || []).filter((c: any) => c.story?.key === key);
  const runs: any[] = data?.runs || [];
  const activeStoryRun = runs.find((r: any) => r.workflow === "story_to_tests" && (r.status === "running" || r.status === "waiting_approval"));
  const activeAnyRun = runs.find((r: any) => r.status === "running" || r.status === "waiting_approval");
  return (
    <div>
      <PageHeader title={<>{key} · {issue?.summary || ""}</>} kicker="Story workspace">
        {activeStoryRun && (
          <Link href={`/runs/${activeStoryRun.id}`} className={buttonVariants()}>
            {activeStoryRun.status === "waiting_approval" ? "Resume review" : "View current run"}
          </Link>
        )}
        <Button variant={mine.length || activeStoryRun ? "outline" : "default"} onClick={start}
          disabled={busy || activeStoryRun?.status === "running"}
          title={activeStoryRun?.status === "running" ? "Test generation is already running for this story" : undefined}>
          {busy ? "Starting…" : activeStoryRun?.status === "running" ? "Generating…" : activeStoryRun ? "New run" : "Generate test cases"}
        </Button>
        <AutomateButton storyKey={key} cases={mine} />
      </PageHeader>
      <ErrorNote error={error} />
      {activeAnyRun && (
        <div role="status" className={cn("mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-sm",
          activeAnyRun.status === "waiting_approval" ? "border-amber/40 bg-amber-soft text-amber" : "border-primary/30 bg-primary-soft text-primary")}>
          <div className="flex flex-wrap items-center gap-2">
            <span className={cn("size-2 shrink-0 rounded-full qf-pulse", activeAnyRun.status === "waiting_approval" ? "bg-amber" : "bg-primary")} aria-hidden />
            <span className="font-semibold capitalize">{workflowLabel(activeAnyRun.workflow)}</span>
            <Status s={activeAnyRun.status} />
            {activeAnyRun.status === "running" && activeAnyRun.current_step && (
              <span className="text-xs opacity-80">step: {activeAnyRun.current_step}</span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Link href={`/runs/${activeAnyRun.id}`} className={buttonVariants({ size: "sm" })}>
              {activeAnyRun.status === "waiting_approval" ? "Open & decide" : "Watch progress"}
            </Link>
            <Button size="sm" variant="danger" disabled={terminating} onClick={() => stopRun(activeAnyRun.id)}>
              {terminating ? "Terminating…" : "Terminate"}
            </Button>
          </div>
        </div>
      )}
      <StoryPath storyKey={key} />
      {mine.length > 0 && (
        <Card className="mb-5"><CardHeader><CardTitle>{`Published test cases (${mine.length})`}</CardTitle></CardHeader><CardContent>
          <Table><TableHeader><TableRow><TableHead>Case</TableHead><TableHead>Title</TableHead><TableHead>Execution</TableHead><TableHead>Result</TableHead></TableRow></TableHeader><TableBody>
            {mine.map((c: any) => (
              <TableRow key={c.case_id}>
                <TableCell data-label="Case" className="font-mono text-xs">{c.id}</TableCell>
                <TableCell data-label="Title" className="whitespace-normal text-sm">{c.title}</TableCell>
                <TableCell data-label="Execution"><AutomationBadge value={c.automation} /></TableCell>
                <TableCell data-label="Result"><Status s={c.result} /></TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
          <Link href="/tests" className="mt-3 inline-block text-sm font-semibold text-primary hover:underline">Record results on the Test cases page</Link>
        </CardContent></Card>
      )}
      <div className="grid lg:grid-cols-3 gap-5">
        <Card className="lg:col-span-2"><CardHeader><CardTitle>Story from Jira</CardTitle></CardHeader><CardContent>
          {!issue ? <Empty>Loading…</Empty> : (
            <div className="space-y-4 text-sm">
              <div className="flex gap-2"><Badge variant="indigo">{issue.status}</Badge><Badge>{issue.module}</Badge></div>
              <p className="leading-relaxed">{issue.description}</p>
              <div>
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Acceptance criteria</div>
                <ul className="space-y-1.5">
                  {issue.acceptance_criteria?.map((a: any) => (
                    <li key={a.id} className="flex gap-2">
                      <Badge variant="navy">{a.id}</Badge>
                      <span className="flex-1">{a.text}</span>
                      {req?.testability?.[a.id] != null && (
                        <Badge variant={req.testability[a.id] < 0.6 ? "rose" : "teal"} title="testability">{Math.round(req.testability[a.id] * 100)}%</Badge>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
              {issue.comments?.length > 0 && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Comments</div>
                  <ul className="space-y-2">
                    {issue.comments.map((c: any, i: number) => (
                      <li key={i} className="rounded-lg bg-muted px-3 py-2"><span className="font-medium text-heading">{c.author}</span>
                        <pre className="text-[13px] mt-1 font-sans">{c.body}</pre></li>
                    ))}
                  </ul>
                </div>
              )}
              {req?.clarifications?.length > 0 && (
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Product owner answers</div>
                  <ul className="list-disc pl-5">{req.clarifications.map((c: any) => <li key={c.id}><b>{c.question}</b> — {c.answer}</li>)}</ul>
                </div>
              )}
            </div>
          )}
        </CardContent></Card>
        <div className="space-y-5">
          <Assumptions storyKey={key} items={data?.assumptions || []} onChanged={() => reload?.()} />
          <Card><CardHeader><CardTitle>{`Coverage ${cov ? cov.coverage_pct + "%" : ""}`}</CardTitle></CardHeader><CardContent>
            {!cov?.matrix?.length ? <Empty>No run yet.</Empty> : (
              <ul className="space-y-1 text-sm">
                {cov.matrix.map((r: any) => (
                  <li key={r.item} className="flex items-center gap-2">
                    <Badge variant={r.covered ? "teal" : "rose"}>{r.item}</Badge>
                    <span className="text-xs text-muted-foreground truncate">{r.cases.join(", ") || "no case"}</span>
                  </li>
                ))}
              </ul>
            )}
            {admin && cov?.graph?.edges?.length > 0 && (
              <div className="mt-4">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-1">Traceability graph</div>
                <ul className="text-[11px] font-mono text-muted-foreground max-h-40 overflow-auto">
                  {cov.graph.edges.slice(0, 40).map((e: any, i: number) => <li key={i}>{e.src} —{e.rel}→ {e.dst}</li>)}
                </ul>
              </div>
            )}
          </CardContent></Card>
          <Card><CardHeader><CardTitle>Activity</CardTitle></CardHeader><CardContent>
            {!data?.runs?.length ? <Empty>No runs yet.</Empty> : (
              <Table><TableHeader><TableRow><TableHead>Details</TableHead><TableHead>Status</TableHead><TableHead>Started</TableHead></TableRow></TableHeader><TableBody>
                {data.runs.map((r: any) => (
                  <TableRow key={r.id}><TableCell className="py-2 pr-2"><Link className="text-primary text-xs font-mono" href={`/runs/${r.id}`}>{admin ? r.id : "Open"}</Link></TableCell>
                    <TableCell className="pr-2"><div className="flex items-center gap-1.5"><Status s={r.status} />{(r.status === "running" || r.status === "waiting_approval") && <Button size="xs" variant="danger" disabled={terminating} onClick={() => stopRun(r.id)}>Terminate</Button>}</div></TableCell>
                    <TableCell className="text-xs text-muted-foreground">{fmtDate(r.started_at)}</TableCell></TableRow>
                ))}
              </TableBody></Table>
            )}
          </CardContent></Card>
        </div>
      </div>
    </div>
  );
}
