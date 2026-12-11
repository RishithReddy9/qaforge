"use client";
import { useEffect, useState } from "react";
import { Textarea } from "@/components/ui/textarea";
import { get, send, fmtDate } from "../lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, Meter, PageHeader, ScoreRing, SkeletonRows, Stat, Verdict } from "../components/qf";
import { useToast } from "../lib/toast";
import { useTour } from "../components/Tour";
import { useMay } from "../lib/auth";

const tone = (v: string) => (v === "PASS" ? "teal" : v === "OVERRIDDEN" ? "amber" : "rose");
const vTone = (v: string) => (v === "PASS" ? "ok" : v === "OVERRIDDEN" ? "warn" : "bad") as "ok" | "warn" | "bad";

export default function ReleaseGate() {
  const [pol, setPol] = useState<any>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [sel, setSel] = useState<any>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { toast } = useToast();
  const { start } = useTour();
  const may = useMay("release_approvers");

  const load = () => Promise.all([get("/api/gate/policy"), get("/api/gate/runs")]).then(([p, r]) => { setPol(p); setRuns(r); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const act = async (fn: () => Promise<any>) => { setErr(null); setBusy(true); try { await fn(); } catch (e: any) { setErr(String(e.message || e)); toast(String(e.message || e), "error"); } setBusy(false); };
  const open = (id: string) => act(async () => setSel(await get(`/api/gate/runs/${id}`)));
  const evalSample = () => act(async () => { const r = await send("/api/gate/evaluate-local", { base: "HEAD~1", head: "HEAD" }); await load(); setSel(await get(`/api/gate/runs/${r.id}`)); });
  const override = () => act(async () => { setSel(await send(`/api/gate/runs/${sel.id}/override`, { reason })); setReason(""); await load(); toast("Override recorded and audited.", "success"); });

  const a = sel?.assessment;
  return (
    <div className="space-y-5">
      <PageHeader eyebrow="Trust · Release gate" title="Release gate" kicker="A change goes to production only when the score and the impact meet the threshold">
        <Button variant="outline" onClick={() => start("gate")}>How this works</Button>
        <span data-tour="gate-form"><Button onClick={evalSample} disabled={busy || !may} title={may ? undefined : "Only a lead or admin can run this"}>{busy ? "Evaluating…" : "Evaluate the latest commit"}</Button></span>
      </PageHeader>
      <ErrorNote error={err} />

      {pol && (
        <Card><CardHeader><CardTitle>Threshold (change-controlled in policy.yaml)</CardTitle></CardHeader><CardContent>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Stat label="Minimum score" value={pol.min_score} />
            <Stat label="Max impact points" value={pol.max_impact_penalty} />
            <Stat label="CI evidence required" value={pol.require_ci_evidence ? "yes" : "no"} />
            <Stat label="Open P1 allowed" value={pol.max_open_p1} />
            <Stat label="Critical modules" value={pol.critical_modules?.length || "none"} hint={pol.critical_modules?.join(", ") || "set on the Setup page"} />
            <Stat label="Override" value={pol.allow_override ? "lead/admin + reason" : "off"} />
          </div>
        </CardContent></Card>
      )}

      <Card><CardHeader><CardTitle>Recent runs</CardTitle></CardHeader><CardContent>
        {!pol && !err ? <SkeletonRows /> : runs.length === 0 ? <Empty>No runs yet. Add the release-gate job to your pipeline, or evaluate the latest commit above.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>Commit</TableHead><TableHead>PR</TableHead><TableHead>Score</TableHead><TableHead>Impact</TableHead><TableHead>Verdict</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {runs.map((r) => (
              <TableRow key={r.id}>
                <TableCell className="py-2.5 pr-3">{fmtDate(r.created_at)}</TableCell>
                <TableCell className="pr-3 font-mono text-xs">{(r.head_sha || "").slice(0, 8)}</TableCell>
                <TableCell className="pr-3">{r.pr || "-"}</TableCell>
                <TableCell className="pr-3 font-display text-lg font-extrabold tabular-nums">{r.score}</TableCell>
                <TableCell className="pr-3">{r.impact_level}</TableCell>
                <TableCell className="pr-3"><Badge variant={tone(r.verdict)}>{r.verdict}</Badge></TableCell>
                <TableCell className="text-right"><Button size="sm" variant="outline" onClick={() => open(r.id)}>Open</Button></TableCell>
              </TableRow>))}
          </TableBody></Table>)}
      </CardContent></Card>

      {sel && a && (
        <>
          <Verdict tone={vTone(sel.verdict)} word={sel.verdict}
            aside={<div data-tour="gate-score"><ScoreRing value={sel.score} threshold={a.thresholds?.min_score} /></div>}>
            <div className="font-mono text-xs text-muted-foreground">Run {sel.id} · {(sel.head_sha || "").slice(0, 8)}</div>
            <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1">
              <span>Impact: <b className="text-heading">{sel.impact_level}</b> ({sel.impact_penalty} pts, limit {a.thresholds?.max_impact_penalty})</span>
              <span>Files changed: <b className="text-heading">{sel.facts?.totals?.files ?? "-"}</b></span>
              <span>Started by: <b className="text-heading">{sel.requested_by}</b></span>
            </div>
          </Verdict>

          {a.blockers?.length > 0 && (
            <div data-tour="gate-blockers" className="rounded-xl border border-rose/30 bg-rose-soft p-4 text-sm">
              <div className="font-extrabold text-rose">Blockers</div>
              <ul className="mt-1 list-disc space-y-1 pl-5">{a.blockers.map((b: any) => <li key={b.id}>{b.text} <span className="text-muted-foreground">Fix: {b.fix}</span></li>)}</ul>
            </div>)}

          <Card><CardHeader><CardTitle>Where the points went</CardTitle></CardHeader><CardContent>
            <div data-tour="gate-factors" className="space-y-3.5">
              {a.factors.map((f: any) => {
                const pct = f.max ? Math.max(0, 100 - (f.penalty / f.max) * 100) : 100;
                const t = f.penalty === 0 ? "ok" : f.penalty / f.max > 0.5 ? "bad" : "warn";
                return (
                  <div key={f.id} title={f.detail}>
                    <div className="mb-1.5 flex justify-between text-sm"><span className="font-semibold text-heading">{f.name}{f.measured !== undefined && <Badge className="ml-2" variant={f.measured ? "teal" : "amber"}>{f.measured ? "measured" : "estimated"}</Badge>}</span><span className="font-mono text-xs text-muted-foreground">{f.penalty === 0 ? "no points lost" : `−${f.penalty} of ${f.max}`}</span></div>
                    <Meter value={pct} tone={t} label={f.name} />
                    {(f.penalty > 0 || f.measured !== undefined) && <div className="mt-1 text-xs text-muted-foreground">{f.detail}</div>}
                  </div>);
              })}
            </div>
          </CardContent></Card>

          <Card><CardHeader><CardTitle>Summary</CardTitle></CardHeader><CardContent>
            <pre className="rounded-lg bg-muted p-3 font-mono text-xs">{sel.summary}</pre>
            {a.selected_tests?.length > 0 && (
              <div className="mt-4 text-sm"><div className="font-extrabold text-heading">Tests that must pass for this change</div>
                <ul className="mt-1 list-disc pl-5">{a.selected_tests.map((t: any) => <li key={t.test}>{t.test} <span className="text-muted-foreground">({t.why}; {t.status || "no result"})</span></li>)}</ul></div>)}
            {sel.verdict === "BLOCK" && pol?.allow_override && (
              <div className="mt-5 border-t pt-4 text-sm">
                <div className="font-extrabold text-heading">Override (lead or admin, someone other than the person who started the run)</div>
                <Textarea className="mt-2" rows={2} placeholder={`Written reason, at least ${pol.override_min_reason_chars} characters`} value={reason} onChange={(e) => setReason(e.target.value)} />
                <div className="mt-2"><Button variant="outline" onClick={override} disabled={busy || reason.trim().length < pol.override_min_reason_chars}>Override this block</Button></div>
              </div>)}
            {sel.overrides?.length > 0 && <div className="mt-3 text-sm font-semibold text-amber">Overridden by {sel.overrides[0].user}: {sel.overrides[0].reason}</div>}
          </CardContent></Card>
        </>
      )}
    </div>
  );
}
