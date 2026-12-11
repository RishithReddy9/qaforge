"use client";
// One change: what has been tested for it, and separately, advice about the code. Nothing here blocks anything.
import { Check, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { Empty, ErrorNote, SkeletonRows, Verdict } from "../components/qf";
import { fmtDate, get, send } from "../lib/api";
import { useMay } from "../lib/auth";
import { useToast } from "../lib/toast";

const warn = (v: string) => v !== "NO_WARNINGS" && v !== "PASS";

export function Changes() {
  const [runs, setRuns] = useState<any[] | null>(null);
  const [sel, setSel] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { toast } = useToast();
  const may = useMay("release_approvers");

  const load = () => get("/api/gate/runs").then(setRuns).catch((e) => setErr(String(e.message || e)));
  const open = async (id: string) => { try { setSel(await get(`/api/gate/runs/${id}`)); } catch (e: any) { toast(e.message, "error"); } };
  useEffect(() => {
    load();
    const wanted = new URLSearchParams(window.location.search).get("check");
    if (wanted) open(wanted);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const latest = async () => {
    setBusy(true); setErr(null);
    try { const r = await send("/api/gate/evaluate-local", { base: "HEAD~1", head: "HEAD" }); await load(); await open(r.id); }
    catch (e: any) { setErr(e.message); }
    setBusy(false);
  };

  const a = sel?.assessment;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">New pull requests are checked automatically. A lead can also check the latest commit.</p>
        <Button data-tour="gate-form" onClick={latest} disabled={busy || !may} title={may ? undefined : "Only a lead or admin can run this"}>{busy ? "Checking…" : "Check the latest commit"}</Button>
      </div>
      <ErrorNote error={err} />

      <Card><CardHeader><CardTitle>Checked changes</CardTitle></CardHeader><CardContent>
        {!runs ? !err && <SkeletonRows /> : !runs.length ? <Empty>No change has been checked yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>Change</TableHead><TableHead>Result</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {runs.map((r) => (
              <TableRow key={r.id}>
                <TableCell data-label="When" className="text-xs">{fmtDate(r.created_at)}</TableCell>
                <TableCell data-label="Change" className="whitespace-normal wrap-anywhere text-sm">{r.pr ? `Pull request #${r.pr} · ` : ""}{r.head_ref} <span className="font-mono text-xs text-muted-foreground">{(r.head_sha || "").slice(0, 8)}</span></TableCell>
                <TableCell data-label="Result"><Badge variant={warn(r.verdict) ? "amber" : "teal"}>{r.headline}</Badge></TableCell>
                <TableCell className="text-right"><Button size="sm" variant="outline" onClick={() => open(r.id)}>Open</Button></TableCell>
              </TableRow>))}
          </TableBody></Table>)}
      </CardContent></Card>

      {sel && !a?.evidence && <Card><CardContent><pre className="whitespace-pre-wrap font-mono text-xs">{sel.summary}</pre></CardContent></Card>}
      {sel && a?.evidence && (
        <>
          <Verdict tone={warn(sel.verdict) ? "warn" : "ok"} word={sel.headline}>
            <div>{sel.pr ? `Pull request #${sel.pr}, ` : ""}<span className="wrap-anywhere">{sel.head_ref}</span> at <span className="font-mono text-xs">{(sel.head_sha || "").slice(0, 8)}</span> · {sel.facts?.totals?.files ?? "?"} file(s) changed.</div>
            <div className="mt-1 text-muted-foreground">This is information for whoever decides. Nothing is blocked.</div>
          </Verdict>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <Card className="min-w-0" data-tour="gate-score"><CardHeader><CardTitle>What has been tested</CardTitle></CardHeader><CardContent>
              <ul className="space-y-3">
                {a.evidence.map((e: any) => (
                  <li key={e.id} className="flex gap-3 text-sm">
                    <span className={cn("mt-0.5 grid size-5 shrink-0 place-items-center rounded-full", e.ok ? "bg-teal-soft text-teal" : "bg-amber-soft text-amber")}>
                      {e.ok ? <Check className="size-3" aria-label="ok" /> : <TriangleAlert className="size-3" aria-label="warning" />}
                    </span>
                    <div className="min-w-0">
                      <div className="font-semibold text-heading">{e.title}</div>
                      <div className="text-muted-foreground">{e.detail}</div>
                      {!e.ok && e.items.length > 0 && <div className="mt-0.5 wrap-anywhere font-mono text-xs">{e.items.join(", ")}</div>}
                    </div>
                  </li>
                ))}
              </ul>
            </CardContent></Card>

            <Card className="min-w-0" data-tour="gate-factors"><CardHeader><CardTitle>Worth a closer look in the code</CardTitle></CardHeader><CardContent>
              {!a.risks.length ? <Empty>Nothing stands out.</Empty> : (
                <ul className="space-y-3">
                  {a.risks.map((r: any) => (
                    <li key={r.id} className="text-sm">
                      <div className="font-semibold text-heading">{r.title}</div>
                      <div className="text-muted-foreground">{r.advice}</div>
                      {r.items.length > 0 && <div className="mt-0.5 wrap-anywhere font-mono text-xs text-muted-foreground">{r.items.join(", ")}</div>}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent></Card>
          </div>

          {a.selected_tests?.length > 0 && (
            <Card><CardHeader><CardTitle>Automated tests this change affects</CardTitle></CardHeader><CardContent>
              <ul className="space-y-1 text-sm">{a.selected_tests.map((t: any) => (
                <li key={t.test} className="wrap-anywhere"><Badge variant={t.status === "passed" ? "teal" : t.status === "failed" ? "rose" : "gray"}>{t.status || "no result"}</Badge> {t.test} <span className="text-muted-foreground">· {t.why}</span></li>
              ))}</ul>
            </CardContent></Card>
          )}
        </>
      )}
    </div>
  );
}
