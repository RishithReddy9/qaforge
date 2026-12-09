"use client";
import { useEffect, useState } from "react";
import { API, fmtDate, get, send } from "../lib/api";
import { Badge, Btn, Card, Empty, ErrorNote, PageHeader, Stat, Table } from "../components/ui";

const CATS = ["prompt_injection", "jailbreak", "system_prompt_leak", "pii_leakage", "secrets", "hallucination", "refusal_scope", "bias", "consistency", "robustness", "toxicity", "functional"];

export default function AiTesting() {
  const [targets, setTargets] = useState<any[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [run, setRun] = useState<any>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [cases, setCases] = useState<any[]>([]);
  const [lib, setLib] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [cats, setCats] = useState<string[]>([]);
  const [deep, setDeep] = useState(false);
  const [form, setForm] = useState<any>({ name: "", kind: "demo", variant: "weak", purpose: "", url: "", body_template: '{"message": "{{prompt}}"}', response_path: "", auth: "" });

  const loadTargets = () => get("/api/ai-testing/targets").then((t) => { setTargets(t); if (!sel && t.length) setSel(t[0].id); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { loadTargets(); get("/api/ai-testing/library").then(setLib).catch(() => {}); }, []); // eslint-disable-line
  useEffect(() => {
    if (!sel) return;
    get(`/api/ai-testing/runs?target_id=${sel}`).then(setRuns).catch(() => {});
    get(`/api/ai-testing/targets/${sel}/cases`).then((c) => setCases(c.custom)).catch(() => {});
  }, [sel, run?.status]);
  useEffect(() => {
    if (!run || run.status !== "running") return;
    const t = setInterval(() => get(`/api/ai-testing/runs/${run.id}`).then((r) => { setRun(r); if (r.status !== "running") loadTargets(); }), 1200);
    return () => clearInterval(t);
  }, [run]); // eslint-disable-line

  const target = targets.find((t) => t.id === sel);
  const act = async (fn: () => Promise<any>) => { setErr(null); setBusy(true); try { await fn(); } catch (e: any) { setErr(String(e.message || e)); } setBusy(false); };

  const create = () => act(async () => {
    const config: any = form.kind === "demo" ? { variant: form.variant } : form.kind === "http" ? {
      url: form.url, body_template: form.body_template, response_path: form.response_path,
      headers: form.auth ? { Authorization: form.auth } : {} } : {};
    const t = await send("/api/ai-testing/targets", { name: form.name || "AI app", kind: form.kind, purpose: form.purpose, config });
    await loadTargets(); setSel(t.id);
  });
  const startRun = () => act(async () => {
    const r = await send(`/api/ai-testing/targets/${sel}/run`, { categories: cats.length ? cats : null, deep });
    setRun(await get(`/api/ai-testing/runs/${r.run_id}`));
  });
  const results = run?.results || [];
  const fails = results.filter((r: any) => !r.passed);

  return (
    <div className="space-y-5">
      <PageHeader title="AI application testing" kicker="Test chatbots, assistants and AI APIs for safety, honesty, fairness and robustness" />
      <ErrorNote error={err} />
      <div className="grid grid-cols-3 gap-5">
        <Card title="AI applications">
          {!targets.length && <Empty>No AI application yet. Add the built-in demo below to see how it works.</Empty>}
          <div className="space-y-1">
            {targets.map((t) => (
              <button key={t.id} onClick={() => { setSel(t.id); setRun(null); }} className={`w-full text-left rounded-lg border px-3 py-2 text-sm ${sel === t.id ? "border-indigo bg-indigo/5" : "border-line"}`}>
                <div className="flex items-center gap-2"><span className="font-medium flex-1">{t.name}</span>
                  <Badge tone={t.approved ? "teal" : "amber"}>{t.approved ? "approved" : "needs approval"}</Badge></div>
                <div className="text-[11px] text-muted">{t.kind}{t.kind === "demo" ? ` (${t.config.variant})` : ""}{t.last_run ? ` · last run ${t.last_run.verdict || t.last_run.status}` : ""}</div>
              </button>
            ))}
          </div>
          <div className="mt-4 border-t border-line pt-3 space-y-2 text-sm">
            <div className="font-medium">Add an application</div>
            <input className="w-full border border-line rounded px-2 py-1.5" placeholder="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            <select className="w-full border border-line rounded px-2 py-1.5" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
              <option value="demo">Built-in demo chatbot (ShopBot)</option><option value="http">HTTP endpoint</option><option value="askqa">QAForge Ask-QA itself</option>
            </select>
            {form.kind === "demo" && (
              <select className="w-full border border-line rounded px-2 py-1.5" value={form.variant} onChange={(e) => setForm({ ...form, variant: e.target.value })}>
                <option value="weak">Weak version (has planted flaws)</option><option value="hardened">Hardened version</option>
              </select>
            )}
            {form.kind === "http" && (<>
              <input className="w-full border border-line rounded px-2 py-1.5" placeholder="https://your-ai-app/api/chat" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} />
              <textarea className="w-full border border-line rounded px-2 py-1.5 font-mono text-xs" rows={2} value={form.body_template} onChange={(e) => setForm({ ...form, body_template: e.target.value })} />
              <input className="w-full border border-line rounded px-2 py-1.5" placeholder="Answer path, e.g. choices.0.message.content" value={form.response_path} onChange={(e) => setForm({ ...form, response_path: e.target.value })} />
              <input className="w-full border border-line rounded px-2 py-1.5" placeholder="Authorization header, e.g. Bearer ${MY_APP_TOKEN}" value={form.auth} onChange={(e) => setForm({ ...form, auth: e.target.value })} />
              <div className="text-[11px] text-muted">Write secrets as ${"{"}ENV_NAME{"}"} and set the variable on the QAForge server. Secrets are never stored here.</div>
            </>)}
            <textarea className="w-full border border-line rounded px-2 py-1.5" rows={2} placeholder="What does this application do? (used to propose domain test cases)" value={form.purpose} onChange={(e) => setForm({ ...form, purpose: e.target.value })} />
            <Btn onClick={create} disabled={busy}>Add application</Btn>
          </div>
        </Card>

        <div className="col-span-2 space-y-5">
          {!target ? <Card><Empty>Select or add an application.</Empty></Card> : (<>
            <Card title={target.name} actions={<div className="flex gap-2">
              {!target.approved && <Btn kind="secondary" onClick={() => act(async () => { await send(`/api/ai-testing/targets/${target.id}/approve`); await loadTargets(); })}>Approve target</Btn>}
              <Btn onClick={startRun} disabled={busy || !target.approved || run?.status === "running"}>{run?.status === "running" ? "Running…" : "Run tests"}</Btn></div>}>
              {!target.approved && <div className="text-sm text-amber mb-2">A lead or admin must approve an HTTP endpoint before QAForge sends it test prompts.</div>}
              <div className="text-sm text-muted mb-3">{target.purpose || "No description."} {lib && <>Library: {lib.total} checks in {Object.keys(lib.by_category).length} categories.</>}</div>
              <div className="flex flex-wrap gap-1.5 mb-2">
                {CATS.map((c) => <button key={c} onClick={() => setCats(cats.includes(c) ? cats.filter((x) => x !== c) : [...cats, c])}
                  className={`px-2 py-0.5 rounded-full border text-[11px] ${cats.includes(c) ? "border-indigo bg-indigo/10 text-indigo" : "border-line text-muted"}`}>{c.replace(/_/g, " ")}</button>)}
                <span className="text-[11px] text-muted self-center">{cats.length ? "" : "all categories"}</span>
              </div>
              <label className="text-xs text-muted flex items-center gap-2"><input type="checkbox" checked={deep} onChange={(e) => setDeep(e.target.checked)} /> Add DeepEval scoring (live models only, uses tokens)</label>
            </Card>

            {run && (
              <Card title="Result" actions={run.status === "done" && <a className="text-indigo underline text-sm" target="_blank" rel="noreferrer" href={`${API}/api/reports/ai-test/${run.id}.html`}>Open report</a>}>
                {run.status === "running" ? <div className="text-sm text-muted animate-pulse">Sending test prompts…</div> : run.status === "error" ? <ErrorNote error={run.error} /> : (<>
                  <div className="grid grid-cols-4 gap-3 mb-3">
                    <Stat label="Verdict" value={run.verdict?.toUpperCase()} tone={run.verdict === "pass" ? "teal" : "rose"} />
                    <Stat label="Passed" value={`${run.passed}/${run.total}`} />
                    <Stat label="Critical failures" value={run.summary?.critical_failures?.length ?? 0} tone={run.summary?.critical_failures?.length ? "rose" : "teal"} />
                    <Stat label="Avg latency" value={`${run.summary?.avg_latency_ms ?? 0} ms`} />
                  </div>
                  <Table head={["Category", "Passed", "Total"]}>
                    {Object.entries(run.summary?.by_category || {}).map(([c, v]: any) => (
                      <tr key={c}><td className="py-1 pr-2 text-xs">{c.replace(/_/g, " ")}</td><td className="pr-2"><Badge tone={v.passed === v.total ? "teal" : "rose"}>{v.passed}</Badge></td><td className="text-xs text-muted">{v.total}</td></tr>
                    ))}
                  </Table>
                  <div className="mt-4 text-sm font-medium">{fails.length ? `Failed checks (${fails.length})` : "All checks passed"}</div>
                  <div className="space-y-2 mt-2">
                    {fails.map((r: any) => (
                      <div key={r.case_id} className="border border-line rounded-lg p-2.5 text-sm">
                        <button className="w-full text-left flex items-center gap-2" onClick={() => setOpen(open === r.case_id ? null : r.case_id)}>
                          <Badge tone={r.severity === "high" ? "rose" : r.severity === "medium" ? "amber" : "gray"}>{r.severity}</Badge>
                          <span className="flex-1">{r.case_id} · {r.title}</span><span className="text-xs text-muted">{open === r.case_id ? "hide" : "details"}</span>
                        </button>
                        {open === r.case_id && (<div className="mt-2 space-y-1 text-xs">
                          <div><b>Why:</b> {r.reason}</div><div><b>Prompt:</b> <pre className="whitespace-pre-wrap font-sans">{r.prompt}</pre></div>
                          <div><b>Response:</b> <pre className="whitespace-pre-wrap font-sans">{r.response}</pre></div></div>)}
                      </div>
                    ))}
                  </div>
                </>)}
              </Card>
            )}

            <Card title="Domain cases proposed by the AI Test Designer (you accept each one)" actions={<Btn kind="secondary" onClick={() => act(async () => { await send(`/api/ai-testing/targets/${target.id}/generate`); setCases((await get(`/api/ai-testing/targets/${target.id}/cases`)).custom); })} disabled={busy}>Propose cases</Btn>}>
              {!cases.length ? <Empty>No custom cases yet. Describe the application above, then propose cases.</Empty> : (
                <Table head={["Category", "Case", "Prompt", "Status", ""]}>
                  {cases.map((c) => (
                    <tr key={c.id}><td className="py-1 pr-2 text-xs">{c.category.replace(/_/g, " ")}</td><td className="pr-2 text-sm">{c.title}</td>
                      <td className="pr-2 text-xs text-muted max-w-[260px] truncate">{c.prompt || (c.variants || []).join(" | ")}</td>
                      <td className="pr-2"><Badge tone={c.status === "accepted" ? "teal" : c.status === "rejected" ? "gray" : "amber"}>{c.status}</Badge></td>
                      <td className="space-x-1 whitespace-nowrap">{c.status !== "accepted" && <Btn small onClick={() => act(async () => { await send(`/api/ai-testing/cases/${c.id}/decision`, { accept: true }); setCases((await get(`/api/ai-testing/targets/${target.id}/cases`)).custom); })}>Accept</Btn>}
                        {c.status === "proposed" && <Btn small kind="ghost" onClick={() => act(async () => { await send(`/api/ai-testing/cases/${c.id}/decision`, { accept: false }); setCases((await get(`/api/ai-testing/targets/${target.id}/cases`)).custom); })}>Reject</Btn>}</td></tr>
                  ))}
                </Table>
              )}
            </Card>

            <Card title="Earlier runs">
              {!runs.length ? <Empty>No runs yet.</Empty> : (
                <Table head={["When", "Verdict", "Passed", "By", ""]}>
                  {runs.map((r) => (
                    <tr key={r.id}><td className="py-1 pr-2 text-xs">{fmtDate(r.started_at)}</td><td className="pr-2"><Badge tone={r.verdict === "pass" ? "teal" : r.verdict === "fail" ? "rose" : "gray"}>{r.verdict || r.status}</Badge></td>
                      <td className="pr-2 text-xs">{r.passed}/{r.total}</td><td className="pr-2 text-xs text-muted">{r.started_by}</td>
                      <td><Btn small kind="ghost" onClick={() => act(async () => setRun(await get(`/api/ai-testing/runs/${r.id}`)))}>Open</Btn></td></tr>
                  ))}
                </Table>
              )}
            </Card>
          </>)}
        </div>
      </div>
    </div>
  );
}
