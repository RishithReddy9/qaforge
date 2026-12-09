"use client";
import { useEffect, useState } from "react";
import { get, send, fmtDate } from "../lib/api";
import { Badge, Btn, Card, Empty, ErrorNote, PageHeader, ScoreRing, SkeletonRows, Stat, Table } from "../components/ui";
import { useToast } from "../lib/toast";
import { useTour } from "../components/Tour";

const tone = (v: string) => (v === "PASS" ? "teal" : v === "OVERRIDDEN" ? "amber" : "rose");

export default function ReleaseGate() {
  const [pol, setPol] = useState<any>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [sel, setSel] = useState<any>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { toast } = useToast();
  const { start } = useTour();

  const load = () => Promise.all([get("/api/gate/policy"), get("/api/gate/runs")]).then(([p, r]) => { setPol(p); setRuns(r); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const act = async (fn: () => Promise<any>) => { setErr(null); setBusy(true); try { await fn(); } catch (e: any) { setErr(String(e.message || e)); toast(String(e.message || e), "error"); } setBusy(false); };
  const open = (id: string) => act(async () => setSel(await get(`/api/gate/runs/${id}`)));
  const evalSample = () => act(async () => { const r = await send("/api/gate/evaluate-local", { base: "HEAD~1", head: "HEAD" }); await load(); setSel(await get(`/api/gate/runs/${r.id}`)); });
  const override = () => act(async () => { setSel(await send(`/api/gate/runs/${sel.id}/override`, { reason })); setReason(""); await load(); toast("Override recorded and audited.", "success"); });

  const a = sel?.assessment;
  return (
    <div className="space-y-4">
      <PageHeader title="Release gate" kicker="A change goes to production only when the score and the impact meet the threshold">
        <Btn kind="secondary" onClick={() => start("gate")}>How this works</Btn>
        <span data-tour="gate-form"><Btn onClick={evalSample} disabled={busy}>{busy ? "Evaluating…" : "Evaluate the sample app's latest commit"}</Btn></span>
      </PageHeader>
      <ErrorNote error={err} />
      {pol && (
        <Card title="Threshold (change-controlled in policy.yaml)">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Stat label="Minimum score" value={pol.min_score} />
            <Stat label="Max impact points" value={pol.max_impact_penalty} />
            <Stat label="CI evidence required" value={pol.require_ci_evidence ? "yes" : "no"} />
            <Stat label="Open P1 allowed" value={pol.max_open_p1} />
            <Stat label="Override" value={pol.allow_override ? "lead/admin + reason" : "off"} />
          </div>
        </Card>
      )}
      <Card title="Recent runs">
        {!pol && !err ? <SkeletonRows /> : runs.length === 0 ? <Empty>No runs yet. Add the release-gate job to your pipeline, or evaluate the sample app above.</Empty> : (
          <Table head={["When", "Commit", "PR", "Score", "Impact", "Verdict", ""]}>
            {runs.map((r) => (
              <tr key={r.id} className="border-t">
                <td className="p-2">{fmtDate(r.created_at)}</td>
                <td className="p-2 font-mono">{(r.head_sha || "").slice(0, 8)}</td>
                <td className="p-2">{r.pr || "-"}</td>
                <td className="p-2">{r.score}</td>
                <td className="p-2">{r.impact_level}</td>
                <td className="p-2"><Badge tone={tone(r.verdict)}>{r.verdict}</Badge></td>
                <td className="p-2"><Btn small kind="secondary" onClick={() => open(r.id)}>Open</Btn></td>
              </tr>))}
          </Table>)}
      </Card>
      {sel && a && (
        <Card title={<span>Run {sel.id} <Badge tone={tone(sel.verdict)}>{sel.verdict}</Badge></span>}>
          <div className="mb-4 grid gap-5 md:grid-cols-[auto_1fr] items-center">
            <div data-tour="gate-score" className="justify-self-center"><ScoreRing value={sel.score} threshold={a.thresholds?.min_score} /></div>
            <div data-tour="gate-factors" className="space-y-2">
              <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted mb-1">
                <span>Impact: <b className="text-navy">{sel.impact_level}</b> ({sel.impact_penalty} pts, limit {a.thresholds?.max_impact_penalty})</span>
                <span>Files changed: <b className="text-navy">{sel.facts?.totals?.files ?? "-"}</b></span>
                <span>Started by: <b className="text-navy">{sel.requested_by}</b></span>
              </div>
              {a.factors.map((f: any) => {
                const pct = f.max ? Math.max(0, 100 - (f.penalty / f.max) * 100) : 100;
                const c = f.penalty === 0 ? "bg-teal" : f.penalty / f.max > 0.5 ? "bg-rose" : "bg-amber";
                return (
                  <div key={f.id} title={f.detail}>
                    <div className="flex justify-between text-xs"><span className="text-navy">{f.name}</span><span className="text-muted">{f.penalty === 0 ? "no points lost" : `−${f.penalty} of ${f.max}`}</span></div>
                    <div className="h-2 rounded-full bg-line overflow-hidden" role="meter" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100} aria-label={f.name}><div className={`h-full ${c} transition-all duration-700`} style={{ width: `${pct}%` }} /></div>
                    {f.penalty > 0 && <div className="text-xs text-muted mt-0.5">{f.detail}</div>}
                  </div>);
              })}
            </div>
          </div>
          {a.blockers?.length > 0 && (
            <div data-tour="gate-blockers" className="mb-3 rounded-lg border border-rose/30 bg-rose-soft p-3 text-sm">
              <div className="font-semibold text-rose">Blockers</div>
              <ul className="list-disc pl-5">{a.blockers.map((b: any) => <li key={b.id}>{b.text} <span className="text-muted">Fix: {b.fix}</span></li>)}</ul>
            </div>)}
          <pre className="mb-3 whitespace-pre-wrap rounded-lg bg-canvas p-3 text-xs">{sel.summary}</pre>
          {a.selected_tests?.length > 0 && (
            <div className="mt-3 text-sm"><div className="font-semibold">Tests that must pass for this change</div>
              <ul className="list-disc pl-5">{a.selected_tests.map((t: any) => <li key={t.test}>{t.test} <span className="text-gray-500">({t.why}; {t.status || "no result"})</span></li>)}</ul></div>)}
          {sel.verdict === "BLOCK" && pol?.allow_override && (
            <div className="mt-4 border-t pt-3 text-sm">
              <div className="font-semibold">Override (lead or admin, someone other than the person who started the run)</div>
              <textarea className="mt-1 w-full rounded-lg border border-line p-2" rows={2} placeholder={`Written reason, at least ${pol.override_min_reason_chars} characters`} value={reason} onChange={(e) => setReason(e.target.value)} />
              <Btn kind="secondary" onClick={override} disabled={busy || reason.trim().length < pol.override_min_reason_chars}>Override this block</Btn>
            </div>)}
          {sel.overrides?.length > 0 && <div className="mt-3 text-sm text-amber">Overridden by {sel.overrides[0].user}: {sel.overrides[0].reason}</div>}
        </Card>)}
    </div>
  );
}
