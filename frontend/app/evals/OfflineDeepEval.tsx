"use client";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, SkeletonRows } from "../components/qf";
import { fmtDate } from "../lib/api";
import { useLoad } from "../lib/useLoad";

type Measurement = { case: string; metric: string; passed?: boolean; score?: number; reason?: string; error?: string; skipped?: string };
type DeepEvalRun = { status: "recorded" | "missing" | "not_run"; ts?: string; golden_version?: string; rows: Measurement[] };

export function OfflineDeepEval() {
  const { data, error } = useLoad<DeepEvalRun>("/api/admin/evals/offline/deepeval");
  return (
    <Card>
      <CardHeader><CardTitle>Latest DeepEval run</CardTitle></CardHeader>
      <CardContent>
        {error ? <ErrorNote error={error} /> : !data ? <SkeletonRows rows={3} /> : data.status === "not_run" ? (
          <Empty>No DeepEval run recorded.</Empty>
        ) : data.status === "missing" ? (
          <Empty>The latest run has no per-case measurements.</Empty>
        ) : <>
          <p className="mb-3 text-sm text-muted-foreground">{data.ts && fmtDate(data.ts)}{data.golden_version && ` · Dataset ${data.golden_version}`}</p>
          <Table>
            <TableHeader><TableRow><TableHead>Case</TableHead><TableHead>Metric</TableHead><TableHead>Score</TableHead><TableHead>Result</TableHead><TableHead>Details</TableHead></TableRow></TableHeader>
            <TableBody>{data.rows.map((row, index) => <TableRow key={`${row.case}/${row.metric}/${index}`}>
              <TableCell>{row.case}</TableCell><TableCell>{row.metric}</TableCell><TableCell>{row.score?.toFixed(2) ?? "—"}</TableCell>
              <TableCell><Badge variant={row.passed ? "teal" : "rose"}>{row.skipped ? "Missing" : row.error ? "Error" : row.passed ? "Pass" : "Fail"}</Badge></TableCell>
              <TableCell>{row.error || row.skipped || row.reason || "—"}</TableCell>
            </TableRow>)}</TableBody>
          </Table>
        </>}
      </CardContent>
    </Card>
  );
}
