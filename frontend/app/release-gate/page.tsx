"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { get, send, fmtDate } from "../lib/api";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { Empty, ErrorNote, PageHeader, SkeletonRows } from "../components/qf";
import { ImpactCard, impactTone } from "../components/ImpactCard";
import { useToast } from "../lib/toast";
import { useMay } from "../lib/auth";

// older checks may carry BLOCK or OVERRIDDEN from before test evidence became warn-only
const VERDICT: Record<string, [string, "teal" | "amber" | "rose" | "gray"]> = {
  PASS: ["No warnings", "teal"], WARN: ["Warnings", "amber"], BLOCK: ["Blocked (older check)", "rose"], OVERRIDDEN: ["Reviewed (older check)", "gray"],
};

export default function ReleaseGate() {
  const [pol, setPol] = useState<any>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [sel, setSel] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { toast } = useToast();
  const may = useMay("release_approvers");

  const load = () => Promise.all([get("/api/gate/policy"), get("/api/gate/runs")]).then(([p, r]) => { setPol(p); setRuns(r); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const act = async (fn: () => Promise<any>) => { setErr(null); setBusy(true); try { await fn(); } catch (e: any) { setErr(String(e.message || e)); toast(String(e.message || e), "error"); } setBusy(false); };
  const open = (id: string) => act(async () => setSel(await get(`/api/gate/runs/${id}`)));
  const evalSample = () => act(async () => { const r = await send("/api/gate/evaluate-local", { base: "HEAD~1", head: "HEAD" }); await load(); setSel(await get(`/api/gate/runs/${r.id}`)); });

  const a = sel?.assessment;
  const warnings: any[] = [...(a?.blockers || []), ...(a?.warnings || [])];
  const risks: any[] = a?.risk_advice || (a?.factors || []).filter((f: any) => f.penalty > 0);
  return (
    <div className="space-y-5">
      <PageHeader eyebrow="Work · Impact analyzer" title="Impact analyzer" kicker="Change impact and what has been tested for a change. It warns you; it never blocks.">
        <Link href="/cycles" className={buttonVariants({ variant: "outline" })}>Test cycles and releases</Link>
        <span data-tour="gate-form"><Button onClick={evalSample} disabled={busy || !may} title={may ? undefined : "Only a lead or admin can run this"}>{busy ? "Checking…" : "Check the latest commit"}</Button></span>
      </PageHeader>
      <ErrorNote error={err} />

      <Card><CardHeader><CardTitle>Recent checks</CardTitle></CardHeader><CardContent>
        {!pol && !err ? <SkeletonRows /> : runs.length === 0 ? <Empty>No checks yet. Open pull requests are checked automatically.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>Commit</TableHead><TableHead>Pull request</TableHead><TableHead>Result</TableHead><TableHead>Impact</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {runs.map((r) => (
              <TableRow key={r.id}>
                <TableCell data-label="When" className="py-2.5 pr-3">{fmtDate(r.created_at)}</TableCell>
                <TableCell data-label="Commit" className="pr-3 font-mono text-xs">{(r.head_sha || "").slice(0, 8)}</TableCell>
                <TableCell data-label="Pull request" className="pr-3">{r.pr || "-"}</TableCell>
                <TableCell data-label="Result" className="pr-3"><Badge variant={VERDICT[r.verdict]?.[1] || "gray"}>{VERDICT[r.verdict]?.[0] || r.verdict || "-"}</Badge></TableCell>
                <TableCell data-label="Impact" className="pr-3">{r.impact_level ? <Badge variant={impactTone(r.impact_level)}>{r.impact_level}</Badge> : "-"}</TableCell>
                <TableCell className="text-right"><Button size="sm" variant="outline" onClick={() => open(r.id)}>Open</Button></TableCell>
              </TableRow>))}
          </TableBody></Table>)}
      </CardContent></Card>

      {sel && a && (
        <>
          <Card data-tour="gate-score"><CardHeader><CardTitle>{`Impact analyzer for ${(sel.head_sha || "").slice(0, 8)}`}</CardTitle></CardHeader><CardContent className="space-y-3 text-sm">
            {warnings.length > 0 ? (
              <div data-tour="gate-blockers" className="rounded-lg border border-amber/40 bg-amber-soft p-3">
                <div className="font-extrabold text-amber">Warnings</div>
                <ul className="mt-1 list-disc space-y-1 pl-5">{warnings.map((b: any) => <li key={b.id || b.text}>{b.text} {b.fix && <span className="text-muted-foreground">To fix: {b.fix}</span>}</li>)}</ul>
              </div>
            ) : <p className="font-semibold text-teal">No gaps found in this impact analysis.</p>}
            {a.selected_tests?.length > 0 && (
              <div><div className="font-extrabold text-heading">Tests affected by this change</div>
                <ul className="mt-1 list-disc pl-5">{a.selected_tests.map((t: any) => <li key={t.test}>{t.test} <span className="text-muted-foreground">({t.why}; {t.status || "no result"})</span></li>)}</ul></div>)}
          </CardContent></Card>

          <ImpactCard run={sel} threshold={pol?.max_impact_penalty} />

          <Card><CardHeader><CardTitle>Code-risk advice</CardTitle></CardHeader><CardContent data-tour="gate-factors">
            {!risks.length ? <Empty>Nothing stands out about this change.</Empty> : (
              <ul className="space-y-2 text-sm">{risks.map((f: any, i: number) => <li key={f.id || i}><b className="text-heading">{f.name || f.title}</b> <span className="text-muted-foreground">{f.detail || f.text}</span></li>)}</ul>
            )}
            <p className="mt-3 text-xs text-muted-foreground">Advice from the shape of the change, separate from CI test results.</p>
          </CardContent></Card>
        </>
      )}
    </div>
  );
}
