"use client";
import { ArrowRight, Check } from "lucide-react";
import Link from "next/link";
import { format } from "./components/MetricCharts";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { cn } from "@/lib/utils";
import { currentUser, fmtDate, send } from "./lib/api";
import { usePoll } from "./lib/usePoll";
import { useAuth } from "./lib/auth";
import { useToast } from "./lib/toast";
import { useTour } from "./components/Tour";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, Meter, PageHeader, SkeletonRows, Stat, Status } from "./components/qf";
import { CoverageCard } from "./components/CoverageCard";

export default function Dashboard() {
  const router = useRouter();
  const { me } = useAuth();
  const { toast } = useToast();
  const { start } = useTour();
  const { data: m, error } = usePoll<any>("/api/insights", 5000, () => true);
  const { data: runs } = usePoll<any[]>("/api/runs?limit=12", 3000, () => true);
  const { data: approvals } = usePoll<any[]>("/api/approvals", 3000, () => true);
  const { data: notices } = usePoll<any[]>("/api/notices", 10000, () => true);
  const { data: stories } = usePoll<any[]>("/api/stories", 10000, () => true);
  const focus = stories?.find((s) => s.status === "Ready for QA") || stories?.find((s) => /refund/i.test(s.title)) || stories?.[0];
  const [report, setReport] = useState<any>(null);
  const [impact, setImpact] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const { data: allApprovals } = usePoll<any[]>("/api/approvals?status=all", 8000, () => true);
  const { data: conns } = usePoll<any>("/api/connections", 15000, () => true);
  const { data: gateRuns } = usePoll<any[]>("/api/gate/runs", 15000, () => true);
  const { data: ci } = usePoll<any[]>("/api/ci/runs", 8000, () => true);
  const { data: ready } = usePoll<any>("/api/governance/readiness", 20000, () => true);
  const { data: redteam } = usePoll<any>("/api/safety/latest", 20000, () => true);
  const { data: evalRows } = usePoll<any[]>("/api/admin/evals", 20000, () => true);
  const evals = (() => { const m = new Map<string, any>(); evalRows?.forEach((e) => { if (!m.has(e.metric)) m.set(e.metric, e); }); return [...m.values()]; })();
  const realConn = conns ? ["ATLASSIAN_MODE", "CI_MODE"].some((k) => Object.values<any>(conns).some((sys) => sys[k] && sys[k].value && sys[k].value !== "mock")) : false;
  const decided = (allApprovals || []).some((a) => a.status !== "pending");
  const failed = (ci || []).flatMap((r) => r.results.filter((x: any) => x.status === "failed"));
  const checklist = [
    { done: realConn, label: "Connect your tools", hint: "Jira, GitHub and a model. Optional: demo data works without them.", href: "/connections", cta: "Open Setup" },
    { done: (runs?.length ?? 0) > 0, label: "Generate your first tests", hint: "Pick a story and let the agents draft test cases.", href: "/stories", cta: "Open Stories" },
    { done: decided, label: "Make your first approval", hint: "Review what the agent proposes and approve or reject it.", href: "/review", cta: "Open Review queue" },
    { done: (gateRuns?.length ?? 0) > 0, label: "Check a release", hint: "Score a change before it goes to production.", href: "/release-gate", cta: "Open Release gate" },
  ];
  const doneCount = checklist.filter((c) => c.done).length;
  const loaded = !!(runs && allApprovals && conns);
  const needs = [
    ...(approvals?.length ? [{ tone: "amber", count: approvals.length, text: `${approvals.length} approval${approvals.length > 1 ? "s" : ""} waiting for a person`, href: "/review", cta: "Review" }] : []),
    ...(failed.length ? [{ tone: "rose", count: failed.length, text: `${failed.length} failed test${failed.length > 1 ? "s" : ""} to triage`, href: "/triage", cta: "Triage" }] : []),
    ...(gateRuns?.some((g) => g.verdict === "BLOCK") ? [{ tone: "rose", count: 1, text: "A release is blocked by the gate", href: "/release-gate", cta: "See why" }] : []),
  ];
  const needCount = needs.reduce((n, x) => n + x.count, 0);

  const act = async (name: string, fn: () => Promise<void>) => {
    setBusy(name);
    try { await fn(); } catch (e: any) { toast(e.message, "error"); } finally { setBusy(""); }
  };

  const evalTone = evals.length ? (evals.some((e) => !e.passed) ? "rose" : "teal") : "amber";
  return (
    <div>
      <PageHeader title="Quality at a glance" kicker="Dashboard">
        <Button variant="outline" disabled={!!busy} onClick={() => act("impact", async () => setImpact(await send("/api/impact", {})))}>
          {busy === "impact" ? "Analysing…" : "Impact analysis (last commit)"}
        </Button>
        <Button disabled={!!busy || !focus} onClick={() => act("gen", async () => {
          const r = await send(`/api/stories/${focus.external_id}/generate`, { user: currentUser() });
          router.push(`/runs/${r.run_id}`);
        })}>{busy === "gen" ? "Starting…" : `Generate tests for ${focus?.external_id || "…"}`}</Button>
      </PageHeader>
      <ErrorNote error={error} />

      {/* the lead: what needs you (left) and the four trust tiles (right) */}
      <div className="mb-8 grid gap-4 lg:grid-cols-5">
        <section data-tour="needs-you" className="qf-sidebar relative overflow-hidden rounded-3xl p-6 text-sidebar-foreground ring-1 ring-sidebar-border sm:p-8 lg:col-span-3">
          <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-sidebar-foreground/60">Hello {me?.display_name || "there"}</div>
          {!loaded ? <Skeleton className="mt-6 h-32 w-full bg-sidebar-accent" /> : (
            <>
              <div className="mt-3 flex items-end gap-5">
                <div className={cn("font-display text-[7rem] leading-[0.8] font-black tabular-nums sm:text-[10rem]", needCount ? "text-ember" : "text-teal")}>{needCount}</div>
                <div className="pb-2 font-display text-2xl leading-tight font-extralight text-sidebar-accent-foreground sm:text-4xl">
                  {needCount === 0 ? <>nothing is<br />waiting for you</> : <>{needCount === 1 ? "thing needs" : "things need"}<br />you</>}
                </div>
              </div>
              {needs.length > 0 && (
                <ul className="mt-6 grid gap-2">
                  {needs.map((n) => (
                    <li key={n.href}>
                      <Link href={n.href} className="group flex items-center justify-between gap-3 rounded-xl bg-sidebar-accent/70 px-4 py-3 ring-1 ring-sidebar-border transition-colors hover:bg-sidebar-accent">
                        <span className="flex items-center gap-2.5 text-sm text-sidebar-accent-foreground">
                          <span className={cn("size-2.5 rounded-full", n.tone === "amber" ? "bg-amber" : "bg-rose")} aria-hidden />{n.text}
                        </span>
                        <span className="flex items-center gap-1 text-sm font-bold text-ember">{n.cta}<ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" aria-hidden /></span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </section>

        <div data-tour="trust" className="grid grid-cols-2 gap-3 lg:col-span-2">
          <Link href="/governance" className="group col-span-2 block"><Stat label="Governance & security" value={ready ? (ready.ready ? "Ready" : `${ready.blockers.length} blocker${ready.blockers.length === 1 ? "" : "s"}`) : "—"}
            hint={ready ? `${ready.warnings.length} warning${ready.warnings.length === 1 ? "" : "s"} · ${ready.environment}` : ""} tone={ready ? (ready.ready ? "teal" : "rose") : undefined} /></Link>
          <Link href="/safety" className="group block"><Stat label="Red-team block rate" value={redteam?.ran ? `${Math.round((redteam.guard_rate || 0) * 100)}%` : "not run"}
            hint="prompt injection, PII, secrets" tone={redteam?.ran ? (redteam.guard_rate === 1 ? "teal" : "rose") : "amber"} /></Link>
          <Link href="/evals" className="group block"><Stat label="Evals" value={evals.length ? (evals.some((e) => !e.passed) ? "failing" : "passing") : "not run"}
            hint="latest scorecard" tone={evalTone} /></Link>
        </div>
      </div>

      {loaded && doneCount < checklist.length && (
        <Card className="mb-8" data-tour="checklist"><CardHeader><CardTitle>{`Getting started · ${doneCount} of ${checklist.length}`}</CardTitle><CardAction>{<Button size="sm" variant="ghost" onClick={() => start("main")}>Take the tour</Button>}</CardAction></CardHeader><CardContent>
          <Meter value={(doneCount / checklist.length) * 100} tone="ok" label="Getting started progress" className="mb-4" />
          <ul className="grid gap-x-8 gap-y-3 sm:grid-cols-2">
            {checklist.map((c) => (
              <li key={c.label} className="flex items-start gap-3 text-sm">
                <span className={cn("mt-0.5 grid size-5 shrink-0 place-items-center rounded-full", c.done ? "bg-teal text-card" : "border text-muted-foreground")}>{c.done && <Check className="size-3" aria-hidden />}</span>
                <div className="min-w-0">
                  <div className={c.done ? "text-muted-foreground line-through" : "font-bold text-heading"}>{c.label}</div>
                  {!c.done && <div className="text-xs text-muted-foreground">{c.hint} <Link href={c.href} className="font-semibold text-primary underline underline-offset-2">{c.cta}</Link></div>}
                </div>
              </li>
            ))}
          </ul>
        </CardContent></Card>
      )}

      <div className="mb-8 grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Stat big label="Release readiness" value={m ? `${m.readiness}` : "—"} hint="out of 100"
          tone={m && m.readiness >= 80 ? "teal" : m && m.readiness >= 60 ? "amber" : "rose"} />
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          <Stat label="AI case acceptance" value={m ? `${m.acceptance_rate}%` : "—"} hint={m ? `${m.ai_cases_reviewed} reviewed` : ""} tone="indigo" />
          <Stat label="Traceability" value={m ? `${m.traceability}%` : "—"} hint="stories with tests" />
          <Stat label="Failing tests" value={m?.failing_tests ?? "—"} hint={m?.last_run || ""} tone={m?.failing_tests ? "rose" : "teal"} />
          <Stat label="Failures triaged" value={m ? `${m.failures_triaged}/${m.failures_total}` : "—"} hint={`${m?.quarantined_tests ?? 0} quarantined`} />
          <Link href="/metrics" className="group block"><Stat label="AI cost" value={m ? format(m.total_cost_usd, "usd") : "—"} hint={m ? `${(m.total_tokens / 1000).toFixed(1)}k tokens · see metrics` : ""} /></Link>
          <Link href="/tests" className="group block"><Stat label="Test cases passed" value={m?.tests ? `${m.tests.passed}/${m.tests.total}` : "—"}
            hint={m?.tests ? `${m.tests.failed + m.tests.blocked} failed or blocked · ${m.tests.not_run} not run` : ""}
            tone={!m?.tests ? "navy" : m.tests.failed + m.tests.blocked ? "rose" : m.tests.not_run ? "amber" : "teal"} /></Link>
        </div>
      </div>

      <CoverageCard />

      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2"><CardHeader><CardTitle>Recent workflow runs</CardTitle><CardAction>{<Link className="text-xs font-semibold text-primary" href="/admin#runs">Traces →</Link>}</CardAction></CardHeader><CardContent>
          {!runs ? <SkeletonRows rows={5} /> : !runs.length ? <Empty action={<Link href="/stories"><Button size="sm">Open Stories</Button></Link>}>No runs yet. Generate tests for a story to see the workflow here.</Empty> : (
            <Table><TableHeader><TableRow><TableHead>Workflow</TableHead><TableHead>Subject</TableHead><TableHead>Status</TableHead><TableHead>Step</TableHead><TableHead>Tokens</TableHead><TableHead>Started</TableHead></TableRow></TableHeader><TableBody>
              {runs.map((r) => (
                <TableRow key={r.id} className="cursor-pointer" onClick={() => router.push(`/runs/${r.id}`)}>
                  <TableCell className="py-2.5 pr-3 font-bold text-heading">{r.workflow.replace(/_/g, " ")}</TableCell>
                  <TableCell className="pr-3">{r.subject}</TableCell>
                  <TableCell className="pr-3"><Status s={r.status} /></TableCell>
                  <TableCell className="pr-3 text-xs text-muted-foreground">{r.current_step}</TableCell>
                  <TableCell className="pr-3 font-mono text-xs">{r.tokens?.toLocaleString()}</TableCell>
                  <TableCell className="pr-3 text-xs text-muted-foreground">{fmtDate(r.started_at)}</TableCell>
                </TableRow>
              ))}
            </TableBody></Table>
          )}
        </CardContent></Card>

        <div className="space-y-5">
          <Card><CardHeader><CardTitle>Waiting for you</CardTitle><CardAction>{<Link className="text-xs font-semibold text-primary" href="/review">Review queue →</Link>}</CardAction></CardHeader><CardContent>
            {!approvals?.length ? <Empty>Nothing to approve.</Empty> : (
              <ul className="space-y-2">
                {approvals.slice(0, 6).map((a) => (
                  <li key={a.id}>
                    <Link href={`/runs/${a.run_id}`} className="block rounded-lg border px-3 py-2 transition-colors hover:border-ember/70 hover:bg-muted/50">
                      <div className="flex items-center gap-2"><Badge variant="amber">{a.gate}</Badge><span className="text-xs text-muted-foreground">{a.subject}</span></div>
                      <div className="mt-1 text-sm font-semibold text-heading">{a.title}</div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </CardContent></Card>

          <Card><CardHeader><CardTitle>Notices</CardTitle></CardHeader><CardContent>
            {!notices?.length ? <Empty>No flaky, environment or test data problems reported.</Empty> : (
              <ul className="space-y-2">
                {notices.slice(0, 5).map((n) => (
                  <li key={n.id}>
                    <Link href={n.run_id ? `/runs/${n.run_id}` : "/triage"} className="block rounded-lg border px-3 py-2 transition-colors hover:border-ember/70 hover:bg-muted/50">
                      <div className="flex items-center gap-2"><Badge variant={n.kind === "flaky test" ? "amber" : "gray"}>{n.kind}</Badge><span className="text-xs text-muted-foreground">{fmtDate(n.created_at)}</span></div>
                      <div className="mt-1 break-words text-sm font-semibold text-heading">{n.title}</div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </CardContent></Card>

          <Card><CardHeader><CardTitle>Release readiness</CardTitle><CardAction>{<Button size="sm" variant="outline" disabled={!!busy} onClick={() => act("report", async () => setReport(await send("/api/insights/report", {})))}>
            {busy === "report" ? "Writing…" : "Explain"}</Button>}</CardAction></CardHeader><CardContent>
            {!report ? <div className="text-sm text-muted-foreground">The Insights agent explains the score from live metrics.</div> : (
              <div className="space-y-2 text-sm">
                <div className="font-extrabold text-heading">{report.report.headline}</div>
                <ul className="list-disc pl-5 text-muted-foreground">{report.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
                <ul className="list-disc pl-5">{report.report.highlights.map((h: string) => <li key={h}>{h}</li>)}</ul>
                <div className="font-semibold text-primary">{report.report.recommendation}</div>
              </div>
            )}
          </CardContent></Card>
        </div>
      </div>

      {impact && (
        <Card className="mt-5"><CardHeader><CardTitle>{`Impact analysis: ${impact.selected_tests.length}/${impact.total_tests} tests selected (${impact.runtime_saving_pct}% less regression)`}</CardTitle></CardHeader><CardContent>
          <div className="mb-3 text-sm text-muted-foreground">Changed: {impact.changed_files.join(", ")} · Modules: {impact.changed_modules.join(", ")}</div>
          <Table><TableHeader><TableRow><TableHead>Test</TableHead><TableHead>Why</TableHead><TableHead>Risk</TableHead></TableRow></TableHeader><TableBody>
            {impact.selected_tests.map((t: any) => (
              <TableRow key={t.test}><TableCell className="py-2 pr-3 font-mono text-xs">{t.test}</TableCell><TableCell className="pr-3">{t.reason}</TableCell>
                <TableCell><Badge variant={t.risk === "high" ? "rose" : "gray"}>{t.risk}</Badge></TableCell></TableRow>
            ))}
          </TableBody></Table>
        </CardContent></Card>
      )}
    </div>
  );
}
