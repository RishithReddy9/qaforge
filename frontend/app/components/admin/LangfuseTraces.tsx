"use client";

import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useLoad } from "../../lib/useLoad";
import { Empty, ErrorNote, SkeletonRows } from "../qf";

type Trace = {
  id: string;
  name: string;
  started_at: string | null;
  duration_ms: number | null;
  status: "ok" | "error" | "warning" | "unknown";
  url: string | null;
  activity: { run_id: string | null; steps: number; tool_calls: number; model_calls: number; failed_steps: number } | null;
};

type TracePage = {
  status: "ready" | "setup" | "unavailable";
  detail: string;
  traces: Trace[];
  next_cursor: string | null;
};

const TRACE_STATUS = {
  ok: { label: "Finished", variant: "teal" },
  error: { label: "Failed", variant: "rose" },
  warning: { label: "Warning", variant: "amber" },
  unknown: { label: "Unknown", variant: "gray" },
} as const;

function TraceResults({ days, cursor, previous, next }: {
  days: number;
  cursor: string;
  previous?: () => void;
  next: (cursor: string) => void;
}) {
  const params = new URLSearchParams({ days: String(days) });
  if (cursor) params.set("cursor", cursor);
  const { data, error, load } = useLoad<TracePage>(`/api/admin/observability/langfuse?${params}`);
  const nextCursor = data?.next_cursor;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Langfuse traces</CardTitle>
        <CardAction><Button variant="outline" size="sm" onClick={load}>Refresh traces</Button></CardAction>
      </CardHeader>
      <CardContent className="space-y-3">
        <ErrorNote error={error || (data?.status === "unavailable" ? data.detail : null)} />
        {!data && !error && <SkeletonRows rows={4} />}
        {data?.status === "setup" && <Empty>{data.detail}</Empty>}
        {data?.status === "ready" && (data.traces.length === 0
          ? <Empty>No workspace-tagged traces found in this period. Run a workflow or ask a question to generate a trace.</Empty>
          : <Table>
            <TableHeader><TableRow>
              <TableHead>Operation</TableHead><TableHead>Started</TableHead><TableHead>Root status</TableHead>
              <TableHead>Duration</TableHead><TableHead>QAForge activity</TableHead><TableHead>Trace links</TableHead>
            </TableRow></TableHeader>
            <TableBody>{data.traces.map((trace) => {
              const state = TRACE_STATUS[trace.status];
              const activity = trace.activity;
              return (
                <TableRow key={trace.id}>
                  <TableCell className="min-w-44 whitespace-normal font-medium">{trace.name}</TableCell>
                  <TableCell>{trace.started_at ? new Date(trace.started_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—"}</TableCell>
                  <TableCell><Badge variant={state.variant}>{state.label}</Badge></TableCell>
                  <TableCell>{trace.duration_ms === null ? "—" : trace.duration_ms < 1000 ? `${trace.duration_ms} ms` : `${(trace.duration_ms / 1000).toFixed(1)} s`}</TableCell>
                  <TableCell>
                    {activity ? <><div>{activity.steps} steps · {activity.tool_calls} tool · {activity.model_calls} model</div>
                      {activity.failed_steps > 0 && <div className="text-rose">{activity.failed_steps} failed</div>}</> : "—"}
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-x-3 gap-y-1">
                      {activity?.run_id && <Link className="text-primary hover:underline" href={`/runs/${encodeURIComponent(activity.run_id)}`}>QAForge run</Link>}
                      {trace.url && <a className="text-primary hover:underline" href={trace.url} target="_blank" rel="noreferrer">Open in Langfuse</a>}
                    </div>
                  </TableCell>
                </TableRow>
              );
            })}</TableBody>
          </Table>)}
        {(previous || nextCursor) && <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" disabled={!previous} onClick={previous}>Newer</Button>
          <Button variant="outline" size="sm" disabled={!nextCursor} onClick={() => nextCursor && next(nextCursor)}>Older</Button>
        </div>}
      </CardContent>
    </Card>
  );
}

export function LangfuseTraces({ days }: { days: number }) {
  const [pages, setPages] = useState([""]);
  const cursor = pages[pages.length - 1];
  return (
    <TraceResults key={cursor} days={days} cursor={cursor}
      previous={pages.length > 1 ? () => setPages((items) => items.slice(0, -1)) : undefined}
      next={(value) => setPages((items) => [...items, value])} />
  );
}
