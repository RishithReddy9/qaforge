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

export default function Triage() {
  const { data, error, reload } = usePoll<any[]>("/api/ci/runs", 2500, () => true);
  const { data: defects } = usePoll<any[]>("/api/defects", 4000, () => true);
  const [busy, setBusy] = useState("");
  const { toast } = useToast();
  const mayRetest = useMay("release_approvers");

  const triage = async (ci_run_id: string, test?: string) => {
    setBusy(test || ci_run_id);
    try { await send("/api/ci/triage", { ci_run_id, test, user: currentUser() }); setTimeout(reload, 1500); }
    catch (e: any) { toast(e.message, "error"); } finally { setBusy(""); }
  };

  return (
    <div>
      <PageHeader title="Triage board" kicker="Failure intelligence">
        <Button variant="outline" onClick={async () => { await send("/api/ci/sync"); reload(); }}>Sync CI</Button>
      </PageHeader>
      <ErrorNote error={error} />
      {data && data.length > 0 && (() => {
        const latest = data[0];
        const bad = latest.results.filter((r: any) => r.status === "failed");
        const done = bad.filter((r: any) => r.failure?.category).length;
        return (
          <Verdict tone={bad.length ? "bad" : "ok"} word={bad.length ? `${bad.length} failing` : "All green"}
            aside={bad.length > 0 && <Stat label="Triaged" value={`${done}/${bad.length}`} tone={done === bad.length ? "teal" : "amber"} hint={latest.external_id} />}>
            {bad.length ? `Latest run ${latest.external_id} on ${latest.pipeline}. Each failure is classified; fixes and bug reports wait for a person.` : `Latest run ${latest.external_id} passed.`}
          </Verdict>
        );
      })()}
      {!data && !error ? <Card><CardContent><SkeletonRows rows={5} /></CardContent></Card> : !data?.length ? <Card><CardContent><Empty action={<Button size="sm" onClick={async () => { await send("/api/ci/sync"); reload(); }}>Sync CI now</Button>}>No CI runs synced yet.</Empty></CardContent></Card> : data.map((run) => {
        const failed = run.results.filter((r: any) => r.status === "failed");
        return (
          <Card key={run.id} className="mb-5" data-tour="triage-board"><CardHeader><CardTitle>{<>{run.external_id} · {run.pipeline} <Status s={run.status} /></>}</CardTitle><CardAction>{failed.length > 0 && <Button size="sm" disabled={!!busy} onClick={() => triage(run.external_id)}>Triage all {failed.length} failures</Button>}</CardAction></CardHeader><CardContent>
            <div className="text-xs text-muted-foreground mb-3">commit {run.commit} · {fmtDate(run.started_at)} · {run.results.length} tests, {failed.length} failed</div>
            <Table><TableHeader><TableRow><TableHead>Test</TableHead><TableHead>Result</TableHead><TableHead>Category</TableHead><TableHead>Confidence</TableHead><TableHead>Action taken</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
              {run.results.map((r: any) => {
                const f = r.failure;
                const q = run.quarantined?.[r.test_name];
                return (
                  <TableRow key={r.id} className="align-top">
                    <TableCell className="py-2 pr-3 font-mono text-xs">{r.test_name}{q && <div><Badge variant="amber">quarantined · flakiness {q.flakiness_score}</Badge></div>}</TableCell>
                    <TableCell className="pr-3"><Status s={r.status} />{r.error && <div className="text-[11px] text-muted-foreground mt-1 max-w-md">{r.error.slice(0, 140)}</div>}</TableCell>
                    <TableCell className="pr-3">{f?.category ? <Badge variant={CAT_TONE[f.category]}>{f.category.replace("_", " ")}</Badge> : "—"}</TableCell>
                    <TableCell className="pr-3 text-xs">{f?.confidence != null ? `${Math.round(f.confidence * 100)}%` : ""}</TableCell>
                    <TableCell className="pr-3 text-xs max-w-xs">{f?.action || (f?.status === "needs_human" ? "Waiting for a human" : f?.explanation?.slice(0, 90))}</TableCell>
                    <TableCell className="text-right whitespace-nowrap">
                      {r.status === "failed" && !f?.category && <Button size="sm" disabled={!!busy} onClick={() => triage(run.external_id, r.test_name)}>Triage</Button>}
                      {f?.workflow_run_id && <Link className="text-primary text-xs ml-2" href={`/runs/${f.workflow_run_id}`}>details →</Link>}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody></Table>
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
                  <Button size="sm" variant="outline" onClick={async () => {
                    try {
                      const r = await send(`/api/defects/${d.external_id}/fixed`);
                      if (r.failed?.length) toast(`The retest could not be started. ${r.failed[0]}`, "error");
                      else toast(r.rerun_tests.length ? `Retest started for: ${r.rerun_tests.join(", ")}. ${r.detail}` : "No tests are linked to this bug.", "success");
                    } catch (e: any) { toast(e.message, "error"); }
                  }}>Mark fixed → retest</Button>)}</TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}
