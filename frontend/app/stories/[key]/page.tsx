"use client";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import Link from "next/link";
import { use, useState } from "react";
import { useRouter } from "next/navigation";
import { currentUser, fmtDate, send } from "../../lib/api";
import Assumptions from "./Assumptions";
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
  const [automate, setAutomate] = useState(false);
  const [busy, setBusy] = useState(false);
  const { toast } = useToast();

  const start = async () => {
    setBusy(true);
    try {
      const r = await send(`/api/stories/${key}/generate`, { automate, user: currentUser() });
      router.push(`/runs/${r.run_id}`);
    } catch (e: any) { toast(e.message, "error"); setBusy(false); }
  };

  const issue = data?.issue;
  const req = data?.requirement;
  return (
    <div>
      <PageHeader title={<>{key} · {issue?.summary || ""}</>} kicker="Story workspace">
        <Label className="mr-2 text-sm font-normal text-muted-foreground">
          <Checkbox checked={automate} onCheckedChange={(v) => setAutomate(v === true)} /> also generate automation
        </Label>
        <Button onClick={start} disabled={busy}>{busy ? "Starting…" : "Generate test cases"}</Button>
      </PageHeader>
      <ErrorNote error={error} />
      <div className="grid lg:grid-cols-3 gap-5">
        <Card className="lg:col-span-2"><CardHeader><CardTitle>Story (from Jira via MCP)</CardTitle></CardHeader><CardContent>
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
                  <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">PO clarifications</div>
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
            {cov?.graph?.edges?.length > 0 && (
              <div className="mt-4">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-1">Traceability graph</div>
                <ul className="text-[11px] font-mono text-muted-foreground max-h-40 overflow-auto">
                  {cov.graph.edges.slice(0, 40).map((e: any, i: number) => <li key={i}>{e.src} —{e.rel}→ {e.dst}</li>)}
                </ul>
              </div>
            )}
          </CardContent></Card>
          <Card><CardHeader><CardTitle>QAForge runs</CardTitle></CardHeader><CardContent>
            {!data?.runs?.length ? <Empty>No runs yet.</Empty> : (
              <Table><TableHeader><TableRow><TableHead>Run</TableHead><TableHead>Status</TableHead><TableHead>Started</TableHead></TableRow></TableHeader><TableBody>
                {data.runs.map((r: any) => (
                  <TableRow key={r.id}><TableCell className="py-2 pr-2"><Link className="text-primary text-xs font-mono" href={`/runs/${r.id}`}>{r.id}</Link></TableCell>
                    <TableCell className="pr-2"><Status s={r.status} /></TableCell><TableCell className="text-xs text-muted-foreground">{fmtDate(r.started_at)}</TableCell></TableRow>
                ))}
              </TableBody></Table>
            )}
          </CardContent></Card>
        </div>
      </div>
    </div>
  );
}
