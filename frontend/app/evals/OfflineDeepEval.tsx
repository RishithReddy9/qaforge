"use client";

import { useEffect, useMemo, useState } from "react";
import { Loader2, Play } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, Meter, SkeletonRows, Verdict } from "../components/qf";
import { fmtDate, send } from "../lib/api";
import { useMay } from "../lib/auth";
import { usePoll } from "../lib/usePoll";
import { useToast } from "../lib/toast";
import { caseKind, METRIC_ABOUT, metricLabel, score } from "./deepevalLabels";

type RunStatus = "running" | "passed" | "failed" | "error" | "interrupted" | "missing";
type RunItem = { id: string; kind: "suite" | "on_demand"; status: RunStatus; ts: string; started_by: string; cases: number; golden_version?: string; gates_release: boolean };
type RunList = { runs: RunItem[]; deepeval_ready: boolean; deepeval_problem: string; running: string | null };
type Row = { case: string; metric: string; score?: number; threshold?: number; passed?: boolean; reason?: string; error?: string; skipped?: string };
type MetricSummary = { metric: string; average: number | null; threshold: number | null; cases: number; scored: number; passed_cases: number; errors: number; skipped: number; passed: boolean };
type RunDetail = RunItem & { error: string; metrics: MetricSummary[]; scores: Record<string, number>; rows: Row[]; models?: string; finished_at?: string | null };

const KIND = { suite: "Release gate run", on_demand: "On-demand run" } as const;
const SHORT = { suite: "gate", on_demand: "on demand" } as const;

function result(row: Row) {
  if (row.error) return <Badge variant="amber">Judge error</Badge>;
  if (row.skipped) return <Badge variant="gray">Skipped</Badge>;
  return <Badge variant={row.passed ? "teal" : "rose"}>{row.passed ? "Pass" : "Fail"}</Badge>;
}

function MetricTile({ m }: { m: MetricSummary }) {
  const tone = m.average == null ? "warn" : m.passed ? "ok" : "bad";
  return (
    <div className="flex flex-col gap-2 rounded-xl bg-card px-4 py-3.5 shadow-xs ring-1 ring-foreground/10">
      <div className="flex items-start justify-between gap-2">
        <div className="font-mono text-[10px] font-medium uppercase tracking-widest text-muted-foreground">{metricLabel(m.metric)}</div>
        <Badge variant={m.average == null ? "amber" : m.passed ? "teal" : "rose"}>{m.average == null ? "no score" : m.passed ? "pass" : "fail"}</Badge>
      </div>
      <div className="font-display text-4xl font-extrabold leading-none tabular-nums text-heading">{score(m.average)}</div>
      <Meter value={(m.average ?? 0) * 100} tone={tone} label={`${metricLabel(m.metric)} ${score(m.average)} against threshold ${m.threshold ?? "none"}`} />
      <div className="text-xs text-muted-foreground">
        {m.passed_cases}/{m.scored} cases pass · threshold {m.threshold ?? "—"}
        {m.errors > 0 && <span className="text-amber"> · {m.errors} judge error{m.errors > 1 ? "s" : ""}</span>}
        {m.skipped > 0 && <span> · {m.skipped} skipped</span>}
      </div>
      {METRIC_ABOUT[m.metric] && <div className="text-xs font-extralight text-muted-foreground">{METRIC_ABOUT[m.metric]}</div>}
    </div>
  );
}

export function OfflineDeepEval() {
  const admin = useMay("admin_actions");
  const { toast } = useToast();
  const list = usePoll<RunList>("/api/admin/evals/deepeval/runs", 5000, (d) => !!d?.running);
  const runs = list.data?.runs ?? [];
  const [picked, setPicked] = useState<string>("");
  const [metric, setMetric] = useState("all");
  const [failuresOnly, setFailuresOnly] = useState(false);
  const [starting, setStarting] = useState(false);
  const selected = picked || runs[0]?.id || "";
  const detail = usePoll<RunDetail>(selected ? `/api/admin/evals/deepeval/runs/${selected}` : null, 5000, (d) => d?.status === "running");

  // when a run finishes, the list stops polling: fetch the finished detail once more
  const running = list.data?.running;
  useEffect(() => { if (!running) detail.reload(); }, [running]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = detail.data && detail.data.id === selected ? detail.data : null;
  const rows = useMemo(() => (run?.rows ?? []).filter((r) => (metric === "all" || r.metric === metric) && (!failuresOnly || r.error || r.passed === false)), [run, metric, failuresOnly]);
  const errorRate = run?.scores?.error_rate_max;

  async function start() {
    setStarting(true);
    try {
      const r = await send<{ id: string }>("/api/admin/evals/deepeval/runs");
      setPicked(r.id);
      await list.reload();
      toast("DeepEval run started. It takes several minutes; this page updates by itself.", "success");
    } catch (e: any) {
      toast(String(e.message || e), "error");
    } finally {
      setStarting(false);
    }
  }

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <CardTitle>DeepEval on the golden datasets</CardTitle>
          <CardDescription>Each run scores Ask answers, test cases and bug reports produced from the synthetic golden data, using the judge model.</CardDescription>
          <CardAction className="flex flex-wrap items-center gap-2">
            {runs.length > 0 && (
              <NativeSelect aria-label="Run" className="min-w-64 text-xs" value={selected} onChange={(e) => setPicked(e.target.value)}>
                {runs.map((r) => <option key={r.id} value={r.id}>{fmtDate(r.ts)} · {SHORT[r.kind]} · {r.status}</option>)}
              </NativeSelect>
            )}
            {admin && (
              <Button size="sm" onClick={start} disabled={starting || !!running || list.data?.deepeval_ready === false}>
                {starting || running ? <Loader2 className="animate-spin" aria-hidden /> : <Play aria-hidden />}
                {running ? "Run in progress" : "Run DeepEval now"}
              </Button>
            )}
          </CardAction>
        </CardHeader>
        <CardContent className="space-y-4">
          {list.error ? <ErrorNote error={list.error} /> : !list.data ? <SkeletonRows rows={3} /> : <>
            {list.data.deepeval_ready === false && <ErrorNote error={list.data.deepeval_problem} />}
            {admin && <p className="text-xs text-muted-foreground">Running uses real models and costs tokens. It works on a separate copy of the synthetic data, never on your workspaces, and it does not gate releases: the eval suite in CI does.</p>}
            {!runs.length ? <Empty>No DeepEval run yet. Start one here, or run <code className="font-mono text-xs">python scripts/dev.py evals</code>.</Empty>
              : !run ? <SkeletonRows rows={4} /> : <RunView run={run} errorRate={errorRate} />}
          </>}
        </CardContent>
      </Card>

      {run && run.rows.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Every case in this run</CardTitle>
            <CardAction className="flex flex-wrap items-center gap-2">
              <NativeSelect aria-label="Metric" className="text-xs" value={metric} onChange={(e) => setMetric(e.target.value)}>
                <option value="all">All metrics</option>
                {run.metrics.map((m) => <option key={m.metric} value={m.metric}>{metricLabel(m.metric)}</option>)}
              </NativeSelect>
              <Button size="xs" variant={failuresOnly ? "default" : "outline"} onClick={() => setFailuresOnly(!failuresOnly)}>{failuresOnly ? "Show all" : "Failures only"}</Button>
            </CardAction>
          </CardHeader>
          <CardContent>
            {!rows.length ? <Empty>Nothing failed in this run.</Empty> : (
              <Table>
                <TableHeader><TableRow><TableHead>Output</TableHead><TableHead>Metric</TableHead><TableHead>Score</TableHead><TableHead>Result</TableHead><TableHead>Judge&apos;s reason</TableHead></TableRow></TableHeader>
                <TableBody>{rows.map((r, i) => (
                  <TableRow key={`${r.case}/${r.metric}/${i}`}>
                    <TableCell data-label="Output"><span className="inline-flex flex-col"><span className="text-xs text-muted-foreground">{caseKind(r.case)}</span><span className="font-mono text-xs">{r.case}</span></span></TableCell>
                    <TableCell data-label="Metric">{metricLabel(r.metric)}</TableCell>
                    <TableCell data-label="Score" className="tabular-nums"><span>{score(r.score)}<span className="text-xs text-muted-foreground"> / {r.threshold ?? "—"}</span></span></TableCell>
                    <TableCell data-label="Result">{result(r)}</TableCell>
                    <TableCell data-label="Judge's reason" className="max-w-xl whitespace-normal text-xs text-muted-foreground">{r.error || r.skipped || r.reason || "—"}</TableCell>
                  </TableRow>
                ))}</TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function RunView({ run, errorRate }: { run: RunDetail; errorRate?: number }) {
  const failing = run.metrics.filter((m) => !m.passed);
  const tone = run.status === "running" ? "primary" : run.status === "passed" ? "ok" : run.status === "failed" ? "bad" : "warn";
  const word = { running: "Running", passed: "Passing", failed: "Failing", error: "Did not run", interrupted: "Interrupted", missing: "No detail" }[run.status];
  return (
    <div className="space-y-4">
      <Verdict tone={tone} word={word}
        aside={<div className="flex flex-col items-start gap-1 text-xs text-muted-foreground sm:items-end">
          <Badge variant={run.gates_release ? "navy" : "gray"}>{KIND[run.kind]}</Badge>
          <span>{fmtDate(run.ts)} · {run.started_by}</span>
          {run.golden_version && <span className="font-mono">dataset {run.golden_version}</span>}
        </div>}>
        {run.status === "running" ? <>Loading the synthetic data and scoring with the judge model. Started by {run.started_by}.</>
          : run.status === "interrupted" ? <>The API restarted while this run was in progress. Start a new run.</>
          : run.status === "error" ? <>The run stopped before it produced scores.</>
          : run.status === "missing" ? <>This eval-suite run stored no per-case measurements.</>
          : failing.length ? <>{failing.length} of {run.metrics.length} metrics are below their threshold.{run.gates_release && " This run gates releases."}</>
          : <>Every DeepEval metric is at or above its threshold.{!run.gates_release && " This is a diagnostic run; it does not gate releases."}</>}
      </Verdict>
      {run.error && <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-lg bg-muted p-3 font-mono text-xs text-muted-foreground">{run.error}</pre>}
      {run.metrics.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {run.metrics.map((m) => <MetricTile key={m.metric} m={m} />)}
          {errorRate != null && (
            <div className="flex flex-col gap-2 rounded-xl bg-card px-4 py-3.5 shadow-xs ring-1 ring-foreground/10">
              <div className="font-mono text-[10px] font-medium uppercase tracking-widest text-muted-foreground">{metricLabel("error_rate_max")}</div>
              <div className="font-display text-4xl font-extrabold leading-none tabular-nums text-heading">{Math.round(errorRate * 100)}%</div>
              <div className="text-xs text-muted-foreground">Share of judge calls that failed. Must stay at or below 20%, so a judge outage cannot hide a bad result.</div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
