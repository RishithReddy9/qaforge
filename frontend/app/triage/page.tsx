"use client";
import Link from "next/link";
import { useState } from "react";
import { currentUser, fmtDate, send } from "../lib/api";
import { usePoll } from "../lib/usePoll";
import { useToast } from "../lib/toast";
import { useMay } from "../lib/auth";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { BadgeTone, Empty, ErrorNote, PageHeader, SkeletonRows, Stat, Status, Verdict } from "../components/qf";

const CATEGORY_LABEL: Record<string, string> = {
  product_bug: "Product bug", script_locator: "Script or locator", flaky: "Flaky test",
  environment: "Environment", test_data: "Test data",
};
const GATE_LABEL: Record<string, string> = {
  low_confidence: "Confirm the category", bug: "Review Jira draft", heal: "Review proposed fix",
  publish_pr: "Review pull request publication", quarantine: "Review quarantine proposal",
};

type Failure = {
  category: string | null;
  confidence: number | null;
  action: string;
  explanation: string;
  status: string;
  workflow_run_id: string | null;
  triage_run?: {
    status: string;
    step: string;
    outcome?: string;
    pull_request?: { status: string; pr_url?: string };
  } | null;
};

type TestResult = {
  id: string; test_name: string; name?: string; status: string; error?: string;
  artifact?: string; classname?: string; failure?: Failure;
};
type CIRun = {
  id: string; external_id: string; pipeline: string; number?: number; status: string;
  branch?: string; commit?: string; started_at: string; attempt?: number; url?: string;
  evidence?: string; results: TestResult[]; quarantined?: Record<string, { flakiness_score: number }>;
};

function reportStatus(run: CIRun): { title: string; next: string } {
  if (run.evidence === "pending" || run.status === "running") {
    return { title: "Waiting for test results", next: "Results can be imported after the workflow finishes." };
  }
  if (run.evidence === "expired") {
    return { title: "Test report expired", next: "Rerun the workflow to publish a fresh test report." };
  }
  if (run.evidence === "error") {
    return { title: "Could not read the test report", next: "Check the GitHub run and its report artifact, then sync results again." };
  }
  return {
    title: "No test results available for triage",
    next: run.status === "failed"
      ? "Check the failed job in GitHub. If tests ran, confirm the workflow uploaded a JUnit XML report."
      : "If tests ran, check that the workflow uploaded a JUnit XML report.",
  };
}

function nextStep(failure?: Failure): string {
  const run = failure?.triage_run;
  if (run?.status === "waiting_approval") {
    const gate = run.step?.startsWith("gate:") ? run.step.slice(5) : "";
    return GATE_LABEL[gate] || "Review approval request";
  }
  if (run?.status === "failed") return "Investigate triage failure";
  if (run?.status === "running") return run.step ? "Triage in progress" : "Triage queued";
  if (run?.pull_request?.status === "failed") return "Investigate pull request failure";
  if (run?.pull_request?.status === "not_configured") return "Fix branch available locally";
  if (run?.pull_request?.status === "rejected") return "Pull request publication declined";
  if (failure?.status === "needs_human") return "Investigate manually";
  if (run?.outcome?.includes("No safe patch")) return "Investigate the test script";
  return run?.outcome || failure?.action || (failure?.category ? "Open triage details" : "Awaiting triage");
}

const CAT_TONE: Record<string, BadgeTone> = { product_bug: "rose", flaky: "amber", script_locator: "indigo", environment: "gray", test_data: "gray" };
type WorkflowInventory = { checked_at: string | null; error: string; workflows: {
  id: number; name: string; path: string; state: string; url?: string;
  latest: { status: string; branch: string; commit: string; attempt: number; url?: string } | null;
}[] };

export default function Triage() {
  const { data, error, reload } = usePoll<CIRun[]>("/api/ci/runs", 2500, () => true);
  const { data: inventory, error: inventoryError, reload: reloadInventory } = usePoll<WorkflowInventory>("/api/ci/workflows", 15000, () => true);
  const { data: defects } = usePoll<any[]>("/api/defects", 4000, () => true);
  const [busy, setBusy] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const { toast } = useToast();
  const mayRetest = useMay("release_approvers");
  const latestTests = data?.find((run) => run.results.some((result) => ["passed", "failed"].includes(result.status)));

  const sync = async () => {
    setSyncing(true);
    try {
      const result = await send("/api/ci/sync");
      if (result.errors?.length) toast(result.errors[0], "error");
      reload(); reloadInventory();
    } catch (error) { toast(error instanceof Error ? error.message : "Could not sync GitHub Actions.", "error"); }
    finally { setSyncing(false); }
  };

  const triage = async (ci_run_id: string, test?: string) => {
    setBusy(test || ci_run_id);
    try { await send("/api/ci/triage", { ci_run_id, test, user: currentUser() }); reload(); }
    catch (e: any) { toast(e.message, "error"); } finally { setBusy(""); }
  };

  return (
    <div>
      <PageHeader title="Triage Board" kicker="Recent CI runs and next steps for failed tests">
        <Button variant="outline" onClick={sync} disabled={syncing}>{syncing ? "Syncing results" : "Get latest results"}</Button>
      </PageHeader>
      <ErrorNote error={error} />
      {latestTests && (() => {
        const latest = latestTests;
        const bad = latest.results.filter((r) => r.status === "failed");
        const done = bad.filter((r) => r.failure?.category).length;
        return (
          <Verdict tone={bad.length ? "bad" : "ok"} word={bad.length ? `${bad.length} failing` : "0 failed tests"}
            aside={bad.length > 0 && <Stat label="Classified" value={`${done}/${bad.length}`} tone={done === bad.length ? "teal" : "amber"} hint={latest.external_id} />}>
            {bad.length ? `The latest run with test results, ${latest.pipeline}, has failures. Open a run to see the next step for each failure.` : `No failing tests in the latest run with results from ${latest.pipeline}.`}
          </Verdict>
        );
      })()}
      <section data-tour="triage-board" aria-label="Recent CI runs">
      <h2 className="mb-3 text-lg font-semibold">Recent CI runs</h2>
      {!data && !error ? <Card><CardContent><SkeletonRows rows={5} /></CardContent></Card> : !data?.length ? <Card><CardContent><Empty>No workflow runs collected yet.</Empty></CardContent></Card> : data.map((run) => {
        const failed = run.results.filter((r) => r.status === "failed");
        const passed = run.results.filter((r) => r.status === "passed").length;
        const isOpen = expanded[run.id] ?? (run.id === latestTests?.id);
        const report = run.results.length === 0 ? reportStatus(run) : null;
        const results = [...failed, ...run.results.filter((r) => r.status !== "failed")];
        const unqueued = failed.filter((r) => !r.failure?.category && !r.failure?.workflow_run_id);
        return (
          <Card key={run.id} className="mb-5"><CardHeader>
            <CardTitle>{run.pipeline}{run.number ? ` #${run.number}` : ""} <Status s={run.status} /></CardTitle>
            {run.results.length > 0 && <div className="text-sm text-muted-foreground">{failed.length} failed / {passed} passed</div>}
            {!report && <CardAction><Button size="sm" variant="outline" aria-expanded={isOpen} aria-controls={`tests-${run.id}`}
              onClick={() => setExpanded((current) => ({ ...current, [run.id]: !isOpen }))}>
              {isOpen ? "Hide tests" : "Show tests"}
            </Button></CardAction>}
          </CardHeader><CardContent>
            <div className="text-xs text-muted-foreground mb-3">{run.branch && `${run.branch} · `}commit {run.commit?.slice(0, 8)} · {fmtDate(run.started_at)}{run.attempt && ` · attempt ${run.attempt}`}
              {run.url && <> · <a className="text-primary underline" href={run.url} target="_blank" rel="noreferrer">Open run</a></>}</div>
            {report ? (
              <div className="border-t pt-3 text-sm">
                <p className="font-medium">{report.title}</p>
                <p className="mt-1 text-muted-foreground">{report.next}</p>
              </div>
            ) : <div id={`tests-${run.id}`} hidden={!isOpen}>
            {unqueued.length > 1 && <Button className="mb-3" size="sm" variant="outline" disabled={!!busy}
              onClick={() => triage(run.external_id)}>Start triage for {unqueued.length} failures</Button>}
            {isOpen &&
            <Table><TableHeader><TableRow><TableHead>Test</TableHead><TableHead>Result</TableHead><TableHead>Category</TableHead><TableHead>Confidence</TableHead><TableHead>Next step</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
              {results.map((r) => {
                const f = r.failure;
                const step = r.status === "failed" ? nextStep(f) : "";
                const note = f?.action && f.action !== step ? f.action : f?.explanation;
                const q = run.quarantined?.[r.test_name];
                return (
                  <TableRow key={r.id} className="align-top">
                    <TableCell className="py-2 pr-3 font-mono text-xs">{r.name || r.test_name}{r.artifact && <div className="text-muted-foreground">{r.artifact}{r.classname && ` · ${r.classname}`}</div>}{q && <div><Badge variant="amber">quarantined · flakiness {q.flakiness_score}</Badge></div>}</TableCell>
                    <TableCell className="pr-3"><Status s={r.status} />{r.error && <div className="text-[11px] text-muted-foreground mt-1 max-w-md">{r.error.slice(0, 140)}</div>}</TableCell>
                    <TableCell className="pr-3">{f?.category ? <Badge variant={CAT_TONE[f.category]}>{CATEGORY_LABEL[f.category] || f.category}</Badge> : "—"}</TableCell>
                    <TableCell className="pr-3 text-xs">{f?.confidence != null ? `${Math.round(f.confidence * 100)}%` : ""}</TableCell>
                    <TableCell className="pr-3 text-xs max-w-xs">
                      {r.status === "failed" && <>
                        <div className="font-medium">{step}</div>
                        {note && <div className="mt-1 text-muted-foreground">{note}</div>}
                        {f?.triage_run?.pull_request?.pr_url && <a className="text-primary underline" href={f.triage_run.pull_request.pr_url}
                          target="_blank" rel="noreferrer">Open pull request</a>}
                      </>}
                    </TableCell>
                    <TableCell className="text-right whitespace-nowrap">
                      {r.status === "failed" && !f?.category && !f?.workflow_run_id && <Button size="sm" variant="outline"
                        disabled={!!busy} onClick={() => triage(run.external_id, r.test_name)}>Start triage</Button>}
                      {f?.workflow_run_id && <Link className="text-primary text-xs ml-2" href={`/runs/${f.workflow_run_id}`}>
                        {f.triage_run?.status === "waiting_approval" ? "Open review" : "Triage details"}
                      </Link>}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody></Table>}
            </div>}
          </CardContent></Card>
        );
      })}
      </section>
      <Card data-tour="triage-actions"><CardHeader><CardTitle>Defects</CardTitle></CardHeader><CardContent>
        {!defects?.length ? <Empty>No defects.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Key</TableHead><TableHead>Title</TableHead><TableHead>Severity</TableHead><TableHead>Status</TableHead><TableHead>Source</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {defects.map((d) => (
              <TableRow key={d.id}>
                <TableCell className="py-2 pr-3 font-mono text-xs">{d.external_id || "draft"}</TableCell>
                <TableCell className="pr-3">{d.title}{d.body?.duplicate_reason && <div className="text-[11px] text-amber">{d.body.duplicate_reason}</div>}</TableCell>
                <TableCell className="pr-3"><Badge variant={d.severity === "P1" ? "rose" : "gray"}>{d.severity}</Badge></TableCell>
                <TableCell className="pr-3"><Status s={d.status} /></TableCell>
                <TableCell className="pr-3"><Badge variant={d.source === "ai" ? "indigo" : "gray"}>{d.source}</Badge></TableCell>
                <TableCell>{mayRetest && d.source === "ai" && d.status === "filed" && (
                  <Button size="sm" variant="outline" onClick={async () => { const r = await send(`/api/defects/${d.external_id}/fixed`); toast(`Retest queued for: ${r.rerun_tests.join(", ") || "no linked tests"}`, "success"); }}>Mark fixed → retest</Button>)}</TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
      <Card className="mt-5"><CardHeader><CardTitle>GitHub Actions workflows</CardTitle></CardHeader><CardContent>
        <ErrorNote error={inventoryError || inventory?.error || null} />
        {!inventory && !inventoryError ? <SkeletonRows rows={3} /> : inventory?.workflows.length ? (
          <Table><TableHeader><TableRow><TableHead>Workflow</TableHead><TableHead>Latest run</TableHead><TableHead>Branch</TableHead><TableHead>Revision</TableHead><TableHead>Attempt</TableHead></TableRow></TableHeader>
            <TableBody>{inventory.workflows.map((workflow) => (
              <TableRow key={workflow.id}>
                <TableCell data-label="Workflow">{workflow.url ? <a className="text-primary underline" href={workflow.url} target="_blank" rel="noreferrer">{workflow.name}</a> : workflow.name}
                  <div className="text-xs text-muted-foreground">{workflow.path}{workflow.state !== "active" && workflow.state ? ` · ${workflow.state.replaceAll("_", " ")}` : ""}</div></TableCell>
                <TableCell data-label="Latest run">{workflow.latest ? <Status s={workflow.latest.status} /> : "No runs yet"}</TableCell>
                <TableCell data-label="Branch">{workflow.latest?.branch || "—"}</TableCell>
                <TableCell data-label="Revision">{workflow.latest?.commit.slice(0, 8) || "—"}</TableCell>
                <TableCell data-label="Attempt">{workflow.latest?.attempt ?? "—"}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
        ) : !inventoryError && !inventory?.error && <Empty>{inventory?.checked_at ? "No workflows detected." : "GitHub Actions hasn’t been checked yet."}</Empty>}
      </CardContent></Card>
    </div>
  );
}
