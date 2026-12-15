"use client";

import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, Meter, Sparkline } from "../components/qf";
import { fmtDate } from "../lib/api";
import { METRIC_ABOUT, metricLabel, pct, score, SOURCE_LABEL } from "./deepevalLabels";

export type OnlineMetric = {
  source: string; metric: string; threshold: number | null; samples: number; scored: number; errors: number; skipped: number;
  average: number | null; pass_rate: number | null; offline: number | null; daily: { day: string; average: number; count: number }[];
};
export type OnlineDeepEvalData = {
  sampling: { percent: number; managed_safety: boolean; enabled: boolean; reason: string };
  metrics: OnlineMetric[];
  lowest: { source: string; source_id: string; run_id: string | null; metric: string; score: number; threshold: number | null; reason: string; ts: string }[];
};

function Drift({ m }: { m: OnlineMetric }) {
  if (m.average == null || m.offline == null) return <span className="text-xs text-muted-foreground">offline {score(m.offline)}</span>;
  const d = m.average - m.offline;
  if (Math.abs(d) < 0.05) return <span className="text-xs text-muted-foreground">in line with offline {score(m.offline)}</span>;
  return <Badge variant={d > 0 ? "teal" : "rose"}>{d > 0 ? "+" : ""}{d.toFixed(2)} vs offline {score(m.offline)}</Badge>;
}

function LiveTile({ m }: { m: OnlineMetric }) {
  const passed = m.average != null && (m.threshold == null || m.average >= m.threshold);
  const tone = m.average == null ? "warn" : passed ? "ok" : "bad";
  const series = m.daily.map((d) => d.average);
  return (
    <div className="flex flex-col gap-2 rounded-xl bg-card px-4 py-3.5 shadow-xs ring-1 ring-foreground/10">
      <div className="flex items-start justify-between gap-2">
        <div className="font-mono text-[10px] font-medium uppercase tracking-widest text-muted-foreground">{metricLabel(m.metric)}</div>
        {series.length > 0 && <Sparkline values={series} threshold={m.threshold} tone={tone}
          label={`${metricLabel(m.metric)} daily average over ${series.length} day${series.length > 1 ? "s" : ""}: ${series.map((v) => v.toFixed(2)).join(", ")}`} />}
      </div>
      <div className="font-display text-4xl font-extrabold leading-none tabular-nums text-heading">{score(m.average)}</div>
      <Meter value={(m.average ?? 0) * 100} tone={tone} label={`Live ${metricLabel(m.metric)} ${score(m.average)} against threshold ${m.threshold ?? "none"}`} />
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span>{m.scored} scored · {pct(m.pass_rate)} pass · threshold {m.threshold ?? "—"}</span>
        {m.errors > 0 && <span className="text-amber">{m.errors} judge error{m.errors > 1 ? "s" : ""}</span>}
      </div>
      <Drift m={m} />
      {METRIC_ABOUT[m.metric] && <div className="text-xs font-extralight text-muted-foreground">{METRIC_ABOUT[m.metric]}</div>}
    </div>
  );
}

export function OnlineDeepEval({ data, days }: { data: OnlineDeepEvalData; days: number }) {
  const { sampling, metrics, lowest } = data;
  const sources = Object.keys(SOURCE_LABEL).filter((s) => metrics.some((m) => m.source === s));
  const any = metrics.some((m) => m.samples > 0);
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <CardTitle>DeepEval on live work</CardTitle>
          <CardDescription>
            {sampling.enabled
              ? <>The judge model scores {sampling.percent}% of new Ask answers, story runs and bug drafts in this workspace, in the background, against the same thresholds as the offline gate.</>
              : <>Live scoring is off for this workspace. {sampling.reason}</>}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          {!any ? <Empty>{sampling.enabled ? `Nothing scored in the last ${days} days yet.` : "No live scores in this period."}</Empty>
            : sources.map((s) => {
              const mine = metrics.filter((m) => m.source === s);
              const samples = Math.max(...mine.map((m) => m.samples));
              return (
                <section key={s} aria-label={SOURCE_LABEL[s]}>
                  <div className="mb-2 flex items-baseline justify-between gap-2">
                    <h3 className="font-display text-xl font-extrabold text-heading">{SOURCE_LABEL[s]}</h3>
                    <span className="text-xs text-muted-foreground">{samples} sampled in {days} days</span>
                  </div>
                  {samples ? <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{mine.map((m) => <LiveTile key={m.metric} m={m} />)}</div>
                    : <p className="text-sm text-muted-foreground">None sampled in this period.</p>}
                </section>
              );
            })}
        </CardContent>
      </Card>

      {lowest.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Lowest live scores</CardTitle>
            <CardDescription>Sampled outputs the judge scored below the threshold, worst first. Text was redacted before judging; only scores and reasons are kept.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader><TableRow><TableHead>What</TableHead><TableHead>Metric</TableHead><TableHead>Score</TableHead><TableHead>Judge&apos;s reason</TableHead><TableHead>When</TableHead></TableRow></TableHeader>
              <TableBody>{lowest.map((r, i) => (
                <TableRow key={`${r.source_id}/${r.metric}/${i}`}>
                  <TableCell data-label="What">
                    <span className="inline-flex flex-col">
                      <span className="text-xs text-muted-foreground">{SOURCE_LABEL[r.source] ?? r.source}</span>
                      {r.run_id ? <Link className="text-xs font-semibold underline underline-offset-2" href={`/runs/${r.run_id}`}>Open the run</Link> : <span className="text-xs">An Ask answer</span>}
                    </span>
                  </TableCell>
                  <TableCell data-label="Metric">{metricLabel(r.metric)}</TableCell>
                  <TableCell data-label="Score" className="tabular-nums text-rose"><span>{score(r.score)}<span className="text-xs text-muted-foreground"> / {r.threshold ?? "—"}</span></span></TableCell>
                  <TableCell data-label="Judge's reason" className="max-w-xl whitespace-normal text-xs text-muted-foreground">{r.reason || "—"}</TableCell>
                  <TableCell data-label="When" className="text-xs text-muted-foreground">{fmtDate(r.ts)}</TableCell>
                </TableRow>
              ))}</TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
