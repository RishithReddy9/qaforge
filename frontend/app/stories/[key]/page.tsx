"use client";
import Link from "next/link";
import { use, useState } from "react";
import { useRouter } from "next/navigation";
import { currentUser, fmtDate, send } from "../../lib/api";
import Assumptions from "./Assumptions";
import { AutomationBadge } from "../../components/Automation";
import { Assignee } from "./Assignee";
import { StoryCodeCard } from "./StoryCodeCard";
import { StoryPath } from "./StoryPath";
import { useMay } from "../../lib/auth";
import { useToast } from "../../lib/toast";
import { usePoll } from "../../lib/usePoll";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
  const { toast } = useToast();
  const admin = useMay("admin_actions");

  const start = async () => {
    setBusy(true);
    try {
      const r = await send(`/api/stories/${key}/generate`, { user: currentUser() });
      router.push(`/runs/${r.run_id}`);
    } catch (e: any) { toast(e.message, "error"); setBusy(false); }
  };

  const issue = data?.issue;
  const req = data?.requirement;
  const mine: any[] = (library?.cases || []).filter((c: any) => c.story?.key === key);
  return (
    <div>
      <PageHeader title={<>{key} · {issue?.summary || ""}</>} kicker="Story">
        {mine.length > 0 && <Button variant="outline" onClick={start} disabled={busy}>{busy ? "Starting…" : "Create more test cases"}</Button>}
      </PageHeader>
      <ErrorNote error={error} />
      {data && library && <StoryPath storyKey={key} runs={data.runs} cases={mine} starting={busy} onStart={start} />}
      <StoryCodeCard storyKey={key} />
      {mine.length > 0 && (
        <Card className="mb-5"><CardHeader><CardTitle>{`Test cases (${mine.length})`}</CardTitle></CardHeader><CardContent>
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
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <Card className="min-w-0 lg:col-span-2"><CardHeader><CardTitle>Story, from Jira</CardTitle></CardHeader><CardContent>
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
                  <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">Answers from the product owner</div>
                  <ul className="list-disc pl-5">{req.clarifications.map((c: any) => <li key={c.id}><b>{c.question}</b> — {c.answer}</li>)}</ul>
                </div>
              )}
            </div>
          )}
        </CardContent></Card>
        <div className="min-w-0 space-y-5">
          <Assignee storyKey={key} value={data?.assignment} onChanged={() => reload?.()} />
          <Assumptions storyKey={key} items={data?.assumptions || []} onChanged={() => reload?.()} />
          <Card><CardHeader><CardTitle>{`Coverage ${cov ? cov.coverage_pct + "%" : ""}`}</CardTitle></CardHeader><CardContent>
            {!cov?.matrix?.length ? <Empty>No test cases yet.</Empty> : (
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
          {admin && <Card><CardHeader><CardTitle>QAForge runs</CardTitle></CardHeader><CardContent>
            {!data?.runs?.length ? <Empty>No runs yet.</Empty> : (
              <Table><TableHeader><TableRow><TableHead>Run</TableHead><TableHead>Status</TableHead><TableHead>Started</TableHead></TableRow></TableHeader><TableBody>
                {data.runs.map((r: any) => (
                  <TableRow key={r.id}><TableCell className="py-2 pr-2"><Link className="text-primary text-xs font-mono" href={`/runs/${r.id}`}>{r.id}</Link></TableCell>
                    <TableCell className="pr-2"><Status s={r.status} /></TableCell><TableCell className="text-xs text-muted-foreground">{fmtDate(r.started_at)}</TableCell></TableRow>
                ))}
              </TableBody></Table>
            )}
          </CardContent></Card>}
        </div>
      </div>
    </div>
  );
}
