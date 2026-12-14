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

const CAT_TONE: Record<string, BadgeTone> = { product_bug: "rose", flaky: "amber", script_locator: "indigo", environment: "gray", test_data: "gray" };
type WorkflowInventory = { checked_at: string | null; error: string; workflows: {
  id: number; name: string; path: string; state: string; url?: string;
  latest: { status: string; branch: string; commit: string; attempt: number; url?: string } | null;
}[] };

export default function Triage() {
  const { data, error, reload } = usePoll<any[]>("/api/ci/runs", 2500, () => true);
  const { data: inventory, error: inventoryError, reload: reloadInventory } = usePoll<WorkflowInventory>("/api/ci/workflows", 15000, () => true);
  const { data: defects } = usePoll<any[]>("/api/defects", 4000, () => true);
  const [busy, setBusy] = useState("");
  const { toast } = useToast();
  const mayRetest = useMay("release_approvers");
  const latestTests = data?.find((run) => run.results.some((result: any) => ["passed", "failed"].includes(result.status)));

  const sync = async () => {
    try {
      const result = await send("/api/ci/sync");
      if (result.errors?.length) toast(result.errors[0], "error");
      reload(); reloadInventory();
    } catch (error) { toast(error instanceof Error ? error.message : "Could not sync GitHub Actions.", "error"); }
  };

  const triage = async (ci_run_id: string, test?: string) => {
    setBusy(test || ci_run_id);
    try { await send("/api/ci/triage", { ci_run_id, test, user: currentUser() }); setTimeout(reload, 1500); }
    catch (e: any) { toast(e.message, "error"); } finally { setBusy(""); }
  };

  return (
    <div>
      <PageHeader title="Failures" kicker="Failed tests, sorted by cause">
        <Button variant="outline" onClick={sync}>Get latest results</Button>
      </PageHeader>
      <ErrorNote error={error} />
      <Card className="mb-5"><CardHeader><CardTitle>GitHub Actions workflows</CardTitle></CardHeader><CardContent>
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
      {latestTests && (() => {
        const latest = latestTests;
        const bad = latest.results.filter((r: any) => r.status === "failed");
        const done = bad.filter((r: any) => r.failure?.category).length;
        return (
          <Verdict tone={bad.length ? "bad" : "ok"} word={bad.length ? `${bad.length} failing` : "All green"}
            aside={bad.length > 0 && <Stat label="Sorted" value={`${done}/${bad.length}`} tone={done === bad.length ? "teal" : "amber"} hint={latest.external_id} />}>
            {bad.length ? `The latest run with test results, ${latest.pipeline}, has failures. Fixes and bug reports wait for a person.` : `No failing tests in the latest run with results from ${latest.pipeline}.`}
          </Verdict>
        );
      })()}
      {!data && !error ? <Card><CardContent><SkeletonRows rows={5} /></CardContent></Card> : !data?.length ? <Card><CardContent><Empty>No workflow runs collected yet.</Empty></CardContent></Card> : data.map((run) => {
        const failed = run.results.filter((r: any) => r.status === "failed");
        return (
          <Card key={run.id} className="mb-5" data-tour="triage-board"><CardHeader><CardTitle>{run.pipeline}{run.number ? ` #${run.number}` : ""} <Status s={run.status} /></CardTitle><CardAction>{failed.length > 0 && <Button size="sm" disabled={!!busy} onClick={() => triage(run.external_id)}>Sort all {failed.length} failures</Button>}</CardAction></CardHeader><CardContent>
            <div className="text-xs text-muted-foreground mb-3">{run.branch && `${run.branch} · `}commit {run.commit?.slice(0, 8)} · {fmtDate(run.started_at)}{run.attempt && ` · attempt ${run.attempt}`}
              {run.url && <> · <a className="text-primary underline" href={run.url} target="_blank" rel="noreferrer">Open run</a></>}</div>
            {!run.results.length ? <Empty>{run.evidence === "pending" ? "Waiting for the run to finish." : run.evidence === "error" ? "Could not read the test report." : run.evidence === "expired" ? "The test report has expired on GitHub. Run the workflow again to see results." : "No test report published for this run."}</Empty> :
            <Table><TableHeader><TableRow><TableHead>Test</TableHead><TableHead>Result</TableHead><TableHead>Category</TableHead><TableHead>Confidence</TableHead><TableHead>Action taken</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
              {run.results.map((r: any) => {
                const f = r.failure;
                const q = run.quarantined?.[r.test_name];
                return (
                  <TableRow key={r.id} className="align-top">
                    <TableCell className="py-2 pr-3 font-mono text-xs">{r.name || r.test_name}{r.artifact && <div className="text-muted-foreground">{r.artifact}{r.classname && ` · ${r.classname}`}</div>}{q && <div><Badge variant="amber">quarantined · flakiness {q.flakiness_score}</Badge></div>}</TableCell>
                    <TableCell className="pr-3"><Status s={r.status} />{r.error && <div className="text-[11px] text-muted-foreground mt-1 max-w-md">{r.error.slice(0, 140)}</div>}</TableCell>
                    <TableCell className="pr-3">{f?.category ? <Badge variant={CAT_TONE[f.category]}>{f.category.replace("_", " ")}</Badge> : "—"}</TableCell>
                    <TableCell className="pr-3 text-xs">{f?.confidence != null ? `${Math.round(f.confidence * 100)}%` : ""}</TableCell>
                    <TableCell className="pr-3 text-xs max-w-xs">{/refused|failed|denied|not allowed/i.test(f?.action || "") && <Badge variant="rose" className="mr-1">failed</Badge>}{f?.action || (f?.status === "needs_human" ? "Waiting for a human" : f?.explanation?.slice(0, 90))}</TableCell>
                    <TableCell className="text-right whitespace-nowrap">
                      {r.status === "failed" && !f?.category && <Button size="sm" disabled={!!busy} onClick={() => triage(run.external_id, r.test_name)}>Find the cause</Button>}
                      {f?.workflow_run_id && <Link className="text-primary text-xs ml-2" href={`/runs/${f.workflow_run_id}`}>details →</Link>}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody></Table>}
          </CardContent></Card>
        );
      })}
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
    </div>
  );
}
