"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { currentUser, fmtDate, send } from "./lib/api";
import { usePoll } from "./lib/usePoll";
import { useAuth } from "./lib/auth";
import { useToast } from "./lib/toast";
import { useTour } from "./components/Tour";
import { Badge, Btn, Card, Empty, ErrorNote, PageHeader, SkeletonRows, Stat, Status, Table } from "./components/ui";

export default function Dashboard() {
  const router = useRouter();
  const { me } = useAuth();
  const { toast } = useToast();
  const { start } = useTour();
  const { data: m, error } = usePoll<any>("/api/insights", 5000, () => true);
  const { data: runs } = usePoll<any[]>("/api/runs?limit=12", 3000, () => true);
  const { data: approvals } = usePoll<any[]>("/api/approvals", 3000, () => true);
  const { data: stories } = usePoll<any[]>("/api/stories", 10000, () => true);
  const focus = stories?.find((s) => s.status === "Ready for QA") || stories?.find((s) => /refund/i.test(s.title)) || stories?.[0];
  const [report, setReport] = useState<any>(null);
  const [impact, setImpact] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const { data: allApprovals } = usePoll<any[]>("/api/approvals?status=all", 8000, () => true);
  const { data: conns } = usePoll<any>("/api/connections", 15000, () => true);
  const { data: gateRuns } = usePoll<any[]>("/api/gate/runs", 15000, () => true);
  const { data: ci } = usePoll<any[]>("/api/ci/runs", 8000, () => true);
  const realConn = conns ? ["ATLASSIAN_MODE", "TESTRAIL_MODE", "CI_MODE"].some((k) => Object.values<any>(conns).some((sys) => sys[k] && sys[k].value && sys[k].value !== "mock")) : false;
  const decided = (allApprovals || []).some((a) => a.status !== "pending");
  const failed = (ci || []).flatMap((r) => r.results.filter((x: any) => x.status === "failed"));
  const checklist = [
    { done: realConn, label: "Connect your tools", hint: "Jira, TestRail, GitHub and a model. Optional: demo data works without them.", href: "/connections", cta: "Open Connections" },
    { done: (runs?.length ?? 0) > 0, label: "Try the test drive", hint: "Run the whole flow on sample data in a few minutes.", href: "/test-drive", cta: "Start test drive" },
    { done: decided, label: "Make your first approval", hint: "Review what the agent proposes and approve or reject it.", href: "/review", cta: "Open Review queue" },
    { done: (gateRuns?.length ?? 0) > 0, label: "Check a release", hint: "Score a change before it goes to production.", href: "/release-gate", cta: "Open Release gate" },
  ];
  const doneCount = checklist.filter((c) => c.done).length;
  const loaded = !!(runs && allApprovals && conns);
  const needs = [
    ...(approvals?.length ? [{ tone: "amber", text: `${approvals.length} approval${approvals.length > 1 ? "s" : ""} waiting for a person`, href: "/review", cta: "Review" }] : []),
    ...(failed.length ? [{ tone: "rose", text: `${failed.length} failed test${failed.length > 1 ? "s" : ""} to triage`, href: "/triage", cta: "Triage" }] : []),
    ...(gateRuns?.some((g) => g.verdict === "BLOCK") ? [{ tone: "rose", text: "A release is blocked by the gate", href: "/release-gate", cta: "See why" }] : []),
  ];

  const act = async (name: string, fn: () => Promise<void>) => {
    setBusy(name);
    try { await fn(); } catch (e: any) { toast(e.message, "error"); } finally { setBusy(""); }
  };

  return (
    <div>
      <PageHeader title="Quality at a glance" kicker="Dashboard">
        <Btn kind="secondary" disabled={!!busy} onClick={() => act("impact", async () => setImpact(await send("/api/impact", {})))}>
          {busy === "impact" ? "Analysing…" : "Impact analysis (last commit)"}
        </Btn>
        <Btn disabled={!!busy || !focus} onClick={() => act("gen", async () => {
          const r = await send(`/api/stories/${focus.external_id}/generate`, { user: currentUser() });
          router.push(`/runs/${r.run_id}`);
        })}>{busy === "gen" ? "Starting…" : `Generate tests for ${focus?.external_id || "…"}`}</Btn>
      </PageHeader>
      <ErrorNote error={error} />

      <div data-tour="needs-you" className="mb-5">
        <div className="text-sm text-muted mb-2">Hello {me?.display_name || "there"}. {loaded ? (needs.length ? "Here is what needs you:" : "Nothing is waiting for you right now.") : ""}</div>
        {!loaded ? <div className="qf-skeleton h-12" /> : needs.length > 0 && (
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {needs.map((n) => (
              <Link key={n.href} href={n.href} className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 bg-white hover:shadow-md transition-shadow ${n.tone === "amber" ? "border-amber/50" : "border-rose/40"}`}>
                <span className="flex items-center gap-2 text-sm text-navy"><span className={`h-2.5 w-2.5 rounded-full ${n.tone === "amber" ? "bg-amber" : "bg-rose"}`} />{n.text}</span>
                <span className="text-sm font-medium text-indigo">{n.cta} →</span>
              </Link>
            ))}
          </div>
        )}
      </div>

      {loaded && doneCount < checklist.length && (
        <div data-tour="checklist" className="mb-6 rounded-xl border border-line bg-white p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
            <h2 className="text-[15px] font-semibold text-navy">Getting started · {doneCount} of {checklist.length}</h2>
            <button className="text-xs text-indigo underline" onClick={() => start("main")}>Take the tour</button>
          </div>
          <div className="h-1.5 rounded-full bg-line mb-3 overflow-hidden"><div className="h-full bg-teal transition-all duration-700" style={{ width: `${(doneCount / checklist.length) * 100}%` }} /></div>
          <ul className="grid sm:grid-cols-2 gap-x-6 gap-y-2">
            {checklist.map((c) => (
              <li key={c.label} className="flex items-start gap-2.5 text-sm">
                <span className={`mt-0.5 h-5 w-5 shrink-0 rounded-full grid place-items-center text-[11px] ${c.done ? "bg-teal text-white" : "border border-line text-muted"}`}>{c.done ? "✓" : ""}</span>
                <div className="min-w-0"><div className={c.done ? "text-muted line-through" : "text-navy font-medium"}>{c.label}</div>{!c.done && <div className="text-xs text-muted">{c.hint} <Link href={c.href} className="text-indigo underline">{c.cta}</Link></div>}</div>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-6 gap-3 mb-6">
        <Stat label="Release readiness" value={m ? `${m.readiness}` : "—"} hint="out of 100"
          tone={m && m.readiness >= 80 ? "teal" : m && m.readiness >= 60 ? "amber" : "rose"} />
        <Stat label="AI case acceptance" value={m ? `${m.acceptance_rate}%` : "—"} hint={m ? `${m.ai_cases_reviewed} reviewed` : ""} tone="indigo" />
        <Stat label="Traceability" value={m ? `${m.traceability}%` : "—"} hint="stories with tests" />
        <Stat label="Failing tests" value={m?.failing_tests ?? "—"} hint={m?.last_run || ""} tone={m?.failing_tests ? "rose" : "teal"} />
        <Stat label="Failures triaged" value={m ? `${m.failures_triaged}/${m.failures_total}` : "—"} hint={`${m?.quarantined_tests ?? 0} quarantined`} />
        <Stat label="AI cost" value={m ? `$${m.total_cost_usd}` : "—"} hint={m ? `${(m.total_tokens / 1000).toFixed(1)}k tokens` : ""} />
      </div>

      <div className="grid lg:grid-cols-3 gap-5">
        <Card className="lg:col-span-2" title="Recent workflow runs" actions={<Link className="text-xs text-indigo" href="/admin">Traces →</Link>}>
          {!runs ? <SkeletonRows rows={5} /> : !runs.length ? <Empty action={<Link href="/test-drive"><Btn small>Try the test drive</Btn></Link>}>No runs yet. Generate tests for a story or try the test drive.</Empty> : (
            <Table head={["Workflow", "Subject", "Status", "Step", "Tokens", "Started"]}>
              {runs.map((r) => (
                <tr key={r.id} className="hover:bg-canvas cursor-pointer" onClick={() => router.push(`/runs/${r.id}`)}>
                  <td className="py-2 pr-3 font-medium text-navy">{r.workflow.replace(/_/g, " ")}</td>
                  <td className="pr-3">{r.subject}</td>
                  <td className="pr-3"><Status s={r.status} /></td>
                  <td className="pr-3 text-muted text-xs">{r.current_step}</td>
                  <td className="pr-3 text-xs">{r.tokens?.toLocaleString()}</td>
                  <td className="pr-3 text-xs text-muted">{fmtDate(r.started_at)}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>

        <div className="space-y-5">
          <Card title="Waiting for you" actions={<Link className="text-xs text-indigo" href="/review">Review queue →</Link>}>
            {!approvals?.length ? <Empty>Nothing to approve.</Empty> : (
              <ul className="space-y-2">
                {approvals.slice(0, 6).map((a) => (
                  <li key={a.id}>
                    <Link href={`/runs/${a.run_id}`} className="block rounded-lg border border-line px-3 py-2 hover:border-indigo">
                      <div className="flex items-center gap-2"><Badge tone="amber">{a.gate}</Badge><span className="text-xs text-muted">{a.subject}</span></div>
                      <div className="text-sm mt-1 text-navy">{a.title}</div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="Release readiness" actions={<Btn small kind="secondary" disabled={!!busy}
            onClick={() => act("report", async () => setReport(await send("/api/insights/report", {})))}>
            {busy === "report" ? "Writing…" : "Explain"}</Btn>}>
            {!report ? <div className="text-sm text-muted">The Insights agent explains the score from live metrics.</div> : (
              <div className="text-sm space-y-2">
                <div className="font-semibold text-navy">{report.report.headline}</div>
                <ul className="list-disc pl-5 text-muted">{report.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
                <ul className="list-disc pl-5">{report.report.highlights.map((h: string) => <li key={h}>{h}</li>)}</ul>
                <div className="text-indigo">{report.report.recommendation}</div>
              </div>
            )}
          </Card>
        </div>
      </div>

      {impact && (
        <Card className="mt-5" title={`Impact analysis: ${impact.selected_tests.length}/${impact.total_tests} tests selected (${impact.runtime_saving_pct}% less regression)`}>
          <div className="text-sm text-muted mb-3">Changed: {impact.changed_files.join(", ")} · Modules: {impact.changed_modules.join(", ")}</div>
          <Table head={["Test", "Why", "Risk"]}>
            {impact.selected_tests.map((t: any) => (
              <tr key={t.test}><td className="py-2 pr-3 font-mono text-xs">{t.test}</td><td className="pr-3">{t.reason}</td>
                <td><Badge tone={t.risk === "high" ? "rose" : "gray"}>{t.risk}</Badge></td></tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
