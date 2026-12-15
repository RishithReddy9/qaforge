"use client";

import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, SkeletonRows, Stat, Status } from "../components/qf";
import { useLoad } from "../lib/useLoad";
import { API, getWorkspace } from "../lib/api";
import { OnlineDeepEval, type OnlineDeepEvalData } from "./OnlineDeepEval";

type OnlineSummary = {
  days: number;
  ask: { total: number; cited: number; without_citations: number; blocked: number; errors: number; degraded: number; helpful: number; unhelpful: number };
  workflows: { workflow: string; status: string; count: number }[];
  test_case_feedback: { approved: number; edited: number; rejected: number };
  judge: { counts: Partial<Record<"pending" | "scored" | "interrupted" | "error" | "cancelled" | "unsampled", number>>; average_relevancy: number | null };
  deepeval?: OnlineDeepEvalData;
};

export function OnlineEvals() {
  const { data, error, load } = useLoad<OnlineSummary>("/api/admin/evals/online");
  if (error) return <div><ErrorNote error={error} /><Button variant="outline" size="sm" onClick={load}>Retry</Button></div>;
  if (!data) return <SkeletonRows rows={4} />;
  const { ask, workflows, test_case_feedback: feedback, judge } = data;
  const scored = judge.counts.scored ?? 0;
  const pending = judge.counts.pending ?? 0;
  const failed = (judge.counts.error ?? 0) + (judge.counts.interrupted ?? 0);
  const cancelled = judge.counts.cancelled ?? 0;
  const sampled = scored + pending + failed + cancelled;
  return (
    <div className="space-y-5">
      {data.deepeval && <OnlineDeepEval data={data.deepeval} days={data.days} />}
      <Card>
        <CardHeader>
          <CardTitle>Ask activity in the last {data.days} days</CardTitle>
          <CardAction className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={load}>Refresh</Button>
            <a className="rounded-md border px-2.5 py-1.5 text-xs font-semibold" href={`${API}/api/reports/online-evals.pdf?ws=${encodeURIComponent(getWorkspace())}&days=${data.days}`}>Download PDF</a>
          </CardAction>
        </CardHeader>
        <CardContent>
          {ask.total ? <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Questions" value={ask.total} />
              <Stat label="Answers with citations" value={ask.cited} hint={`${ask.without_citations} without citations`} />
              <Stat label="Blocked or failed" value={ask.blocked + ask.errors} hint={`${ask.blocked} blocked, ${ask.errors} errors`} />
              <Stat label="Marked helpful" value={ask.helpful + ask.unhelpful ? `${ask.helpful}/${ask.helpful + ask.unhelpful}` : "Unrated"} />
            </div>
            {ask.degraded > 0 && <p className="mt-3 text-sm text-muted-foreground">{ask.degraded} used keyword search because embeddings were unavailable.</p>}
          </> : <Empty>No Ask interactions recorded in this workspace for this period.</Empty>}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Sampled Ask quality</CardTitle></CardHeader>
        <CardContent>
          {sampled ? <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Samples from cited answers" value={`${sampled}/${ask.cited}`} />
            <Stat label="Average answer relevancy" value={judge.average_relevancy === null ? "Not scored" : `${Math.round(judge.average_relevancy * 100)}%`} hint={`${scored} scored`} />
            <Stat label="Pending" value={pending} />
            <Stat label="Failed or interrupted" value={failed} hint={`${cancelled} cancelled`} />
          </div> : <Empty>No cited answers sampled for judging in this period.</Empty>}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Agent workflows</CardTitle></CardHeader>
        <CardContent>
          {workflows.length ? <Table>
            <TableHeader><TableRow><TableHead>Workflow</TableHead><TableHead>Status</TableHead><TableHead>Runs</TableHead></TableRow></TableHeader>
            <TableBody>{workflows.map((row) => <TableRow key={`${row.workflow}/${row.status}`}>
              <TableCell>{row.workflow.replaceAll("_", " ")}</TableCell><TableCell><Status s={row.status} /></TableCell><TableCell>{row.count}</TableCell>
            </TableRow>)}</TableBody>
          </Table> : <Empty>No workflows started in this workspace for this period.</Empty>}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Test case draft decisions</CardTitle></CardHeader>
        <CardContent className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Stat label="Approved" value={feedback.approved} />
          <Stat label="Edited" value={feedback.edited} />
          <Stat label="Rejected" value={feedback.rejected} />
        </CardContent>
      </Card>
    </div>
  );
}
