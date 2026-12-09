"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { API, fmtDate, get, send } from "../lib/api";
import { Badge, Btn, Card, Empty, ErrorNote, Json, PageHeader, Stat, Status, Table } from "../components/ui";

const TABS = ["Agents", "LLM & fallbacks", "Runs & traces", "Guardrails", "Audit log", "Project context", "Team memory", "Evals", "Knowledge & MCP", "Notifications", "Safety", "Governance", "Reports"];

export default function Admin() {
  const [tab, setTab] = useState(TABS[0]);
  return (
    <div>
      <PageHeader title="Admin & observability" kicker="Govern the agents" />
      <div className="flex flex-wrap gap-1 mb-5 border-b border-line">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`px-3 py-2 text-sm -mb-px border-b-2 ${tab === t ? "border-indigo text-indigo font-medium" : "border-transparent text-muted hover:text-navy"}`}>{t}</button>
        ))}
      </div>
      {tab === "Agents" && <Agents />}
      {tab === "LLM & fallbacks" && <Llm />}
      {tab === "Runs & traces" && <Runs />}
      {tab === "Guardrails" && <Guardrails />}
      {tab === "Audit log" && <Audit />}
      {tab === "Project context" && <ProjectContext />}
      {tab === "Team memory" && <Memory />}
      {tab === "Evals" && <Evals />}
      {tab === "Knowledge & MCP" && <Knowledge />}
      {tab === "Notifications" && <Notifications />}
      {tab === "Safety" && <Safety />}
      {tab === "Governance" && <Governance />}
      {tab === "Reports" && <Reports />}
    </div>
  );
}

function useLoad<T = any>(path: string, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => get<T>(path).then((d) => { setData(d); setError(null); }).catch((e) => setError(String(e.message || e)));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, deps);
  return { data, error, load };
}

function Agents() {
  const { data, error, load } = useLoad<any[]>("/api/admin/agents");
  const patch = async (name: string, body: any) => { await send(`/api/admin/agents/${name}`, body, "PATCH"); load(); };
  return (
    <Card title="Agent roster (specs are version-controlled YAML)">
      <ErrorNote error={error} />
      <Table head={["Agent", "Responsibility", "Tier", "Tools allowlist", "Autonomy", "Runs", "Tokens", "Errors", "Enabled"]}>
        {data?.map((a) => (
          <tr key={a.agent} className="align-top">
            <td className="py-2 pr-2 font-medium text-navy whitespace-nowrap">{a.agent.replace(/_/g, " ")}<div className="text-[10px] text-muted">v{a.version}</div></td>
            <td className="pr-2 text-xs max-w-xs">{a.description}</td>
            <td className="pr-2"><Badge tone="indigo">{a.model_tier}</Badge></td>
            <td className="pr-2 text-[10px] font-mono text-muted max-w-[220px]">{a.mcp_tools.join(", ")}</td>
            <td className="pr-2">
              <select className="border border-line rounded px-1 py-0.5 text-xs" value={a.autonomy_effective} onChange={(e) => patch(a.agent, { autonomy: e.target.value })}>
                {["L1", "L2", "L3"].map((l) => <option key={l}>{l}</option>)}
              </select>
            </td>
            <td className="pr-2 text-xs">{a.runs}</td>
            <td className="pr-2 text-xs">{a.tokens.toLocaleString()}</td>
            <td className="pr-2 text-xs">{a.errors}</td>
            <td><button onClick={() => patch(a.agent, { enabled: !a.enabled })} className={`text-xs px-2 py-1 rounded-full ${a.enabled ? "bg-teal-soft text-teal" : "bg-rose-soft text-rose"}`}>{a.enabled ? "on" : "killed"}</button></td>
          </tr>
        ))}
      </Table>
      <div className="text-xs text-muted mt-3">L1 = suggest only · L2 = act with approval · L3 = act and notify (reversible actions). The kill switch blocks the agent and all its tool calls immediately.</div>
    </Card>
  );
}

function Llm() {
  const { data } = useLoad<any>("/api/admin/llm");
  const { data: cfg } = useLoad<any>("/api/config");
  const total = data?.by_model.reduce((a: number, r: any) => a + r.calls, 0) || 0;
  const fb = data?.by_model.reduce((a: number, r: any) => a + r.fallbacks, 0) || 0;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Stat label="LLM calls" value={total} />
        <Stat label="Fallback rate" value={total ? `${Math.round((100 * fb) / total)}%` : "0%"} tone={fb ? "amber" : "teal"} />
        <Stat label="External fallback" value={cfg?.allow_external_fallback ? "allowed" : "blocked"} hint="Groq / Gemini" />
        <Stat label="Mode" value={cfg?.llm_mode || "—"} />
      </div>
      {cfg && (
        <Card title="Model tiers (models.yaml)">
          <Table head={["Tier", "Primary (TCS GenAI Lab)", "Fallbacks"]}>
            {Object.entries(cfg.tiers).map(([t, v]: any) => (
              <tr key={t}><td className="py-1.5 pr-2"><Badge tone="indigo">{t}</Badge></td><td className="pr-2 font-mono text-xs">{v.primary}</td>
                <td className="font-mono text-xs">{v.fallbacks.join(" → ")}</td></tr>
            ))}
            <tr><td className="py-1.5 pr-2"><Badge>embeddings</Badge></td><td className="font-mono text-xs">{cfg.embeddings.primary}</td><td className="text-xs text-muted">never falls back (vectors can&apos;t be mixed)</td></tr>
          </Table>
        </Card>
      )}
      <Card title="By provider / model">
        {!data?.by_model.length ? <Empty>No calls yet.</Empty> : (
          <Table head={["Provider", "Model", "Calls", "Fallbacks", "Tokens in/out", "Cost", "Avg latency", "Cache hits", "Errors"]}>
            {data.by_model.map((r: any) => (
              <tr key={r.provider + r.model}><td className="py-1.5 pr-2"><Badge tone={r.provider === "genailab" ? "teal" : r.provider === "mock" ? "gray" : "amber"}>{r.provider}</Badge></td>
                <td className="pr-2 font-mono text-xs">{r.model}</td><td className="pr-2">{r.calls}</td><td className="pr-2">{r.fallbacks}</td>
                <td className="pr-2 text-xs">{r.tokens_in.toLocaleString()} / {r.tokens_out.toLocaleString()}</td><td className="pr-2 text-xs">${r.cost_usd}</td>
                <td className="pr-2 text-xs">{r.avg_latency_ms} ms</td><td className="pr-2 text-xs">{r.cache_hits}</td><td className="text-xs">{r.errors}</td></tr>
            ))}
          </Table>
        )}
      </Card>
      <Card title="Recent calls">
        <Table head={["When", "Agent", "Tier", "Answered by", "Fallback reason", "Tokens", "Status"]}>
          {data?.calls.slice(0, 60).map((c: any) => (
            <tr key={c.id}><td className="py-1 pr-2 text-xs text-muted">{fmtDate(c.created_at)}</td><td className="pr-2 text-xs">{c.agent}</td>
              <td className="pr-2 text-xs">{c.tier}</td><td className="pr-2 text-xs font-mono">{c.model}</td>
              <td className="pr-2 text-[11px] text-amber max-w-xs">{c.fallback_used ? c.fallback_reason : ""}</td>
              <td className="pr-2 text-xs">{c.tokens_in + c.tokens_out}</td><td><Status s={c.status} /></td></tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}

function Runs() {
  const { data } = useLoad<any[]>("/api/runs?limit=100");
  return (
    <Card title="All workflow runs (open one to see its full trace)">
      <Table head={["Run", "Workflow", "Subject", "Status", "Steps", "Tokens", "Cost", "Started"]}>
        {data?.map((r) => (
          <tr key={r.id}><td className="py-1.5 pr-2"><Link className="text-indigo font-mono text-xs" href={`/runs/${r.id}`}>{r.id}</Link></td>
            <td className="pr-2 text-xs">{r.workflow}</td><td className="pr-2 text-xs">{r.subject}</td><td className="pr-2"><Status s={r.status} /></td>
            <td className="pr-2 text-xs">{r.steps}</td><td className="pr-2 text-xs">{r.tokens.toLocaleString()}</td><td className="pr-2 text-xs">${r.cost_usd.toFixed(4)}</td>
            <td className="text-xs text-muted">{fmtDate(r.started_at)}</td></tr>
        ))}
      </Table>
    </Card>
  );
}

function Guardrails() {
  const { data } = useLoad<any>("/api/admin/guardrails");
  return (
    <div className="space-y-5">
      <Card title="Guardrail activity">
        <div className="flex flex-wrap gap-2">
          {data?.counts.map((c: any) => (
            <Badge key={c.layer + c.rule + c.outcome} tone={c.outcome === "blocked" ? "rose" : c.outcome === "flagged" ? "amber" : c.outcome === "redacted" ? "indigo" : "teal"}>
              {c.layer} · {c.rule} · {c.outcome}: {c.count}
            </Badge>
          ))}
        </div>
      </Card>
      <Card title="Events">
        <Table head={["When", "Layer", "Rule", "Outcome", "Details"]}>
          {data?.events.map((e: any) => (
            <tr key={e.id} className="align-top"><td className="py-1 pr-2 text-xs text-muted">{fmtDate(e.ts)}</td><td className="pr-2 text-xs">{e.layer}</td>
              <td className="pr-2 text-xs">{e.rule}</td><td className="pr-2"><Status s={e.outcome} /></td>
              <td className="text-[11px] font-mono text-muted">{JSON.stringify(e.details).slice(0, 200)}</td></tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}

function Audit() {
  const { data } = useLoad<any[]>("/api/admin/audit");
  return (
    <Card title="Audit log — who did what, when, and why">
      <Table head={["When", "Actor", "Action", "Target", "Details"]}>
        {data?.map((a) => (
          <tr key={a.id} className="align-top"><td className="py-1 pr-2 text-xs text-muted whitespace-nowrap">{fmtDate(a.ts)}</td>
            <td className="pr-2 text-xs">{a.actor}</td><td className="pr-2 text-xs font-medium">{a.action}</td><td className="pr-2 text-xs font-mono">{a.target}</td>
            <td className="text-[11px] font-mono text-muted">{JSON.stringify(a.details).slice(0, 220)}</td></tr>
        ))}
      </Table>
    </Card>
  );
}

function ProjectContext() {
  const { data } = useLoad<any>("/api/admin/project-context");
  const ctx = data?.context || {};
  return (
    <div className="space-y-5">
      <Card title="Project context — facts QAForge never asks the PO about">
        <div className="text-sm text-muted mb-3">
          Edit <code>{data?.file || "project_context.yaml"}</code> in your editor (changes are picked up automatically). At most{" "}
          <b className="text-navy">{data?.max_blocking ?? 3}</b> questions per story reach the PO. Run <code>python scripts/dev.py context-draft</code> to draft facts from your Confluence pages.
        </div>
        {!ctx.facts?.length && !Object.keys(ctx.glossary || {}).length ? <Empty>The context file is empty or missing.</Empty> : (
          <>
            <Table head={["Id", "Fact"]}>
              {(ctx.facts || []).map((f: any) => (
                <tr key={f.id} className="align-top"><td className="py-1.5 pr-3"><Badge tone="teal">{f.id}</Badge></td><td className="text-sm py-1.5">{f.statement}</td></tr>
              ))}
              {Object.entries(ctx.glossary || {}).map(([k, v]) => (
                <tr key={k} className="align-top"><td className="py-1.5 pr-3"><Badge>glossary</Badge></td><td className="text-sm py-1.5"><b>{k}</b>: {String(v)}</td></tr>
              ))}
            </Table>
            {ctx.standard_checks?.length > 0 && (
              <div className="mt-4 text-sm"><div className="text-xs font-semibold uppercase tracking-wide text-muted mb-1">Standard checks added to every matching story</div>
                <ul className="list-disc pl-5">{ctx.standard_checks.flatMap((b: any) => (b.checks || []).map((c: any) => (
                  <li key={c.name}>{c.name} <span className="text-xs text-muted">({(b.applies_to_modules || []).join(", ")})</span></li>)))}</ul></div>
            )}
          </>
        )}
      </Card>
      <Card title={`Remembered PO decisions (${data?.decisions?.length ?? 0}) — never asked again`}>
        {!data?.decisions?.length ? <Empty>None yet. Answers you give at a clarify gate are remembered here.</Empty> : (
          <Table head={["Question", "Answer", "From"]}>
            {data.decisions.map((d: any) => (
              <tr key={d.id} className="align-top"><td className="py-1.5 pr-3 text-sm">{d.question}</td><td className="pr-3 text-sm">{d.answer}</td><td className="text-xs text-muted">{d.source}</td></tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}

function Memory() {
  const { data, load } = useLoad<any[]>("/api/admin/memory");
  return (
    <Card title="Team memory — conventions and preferences used in every draft (editable)">
      {!data?.length ? <Empty>No memory yet.</Empty> : (
        <Table head={["Kind", "Content", "Source", "Active"]}>
          {data.map((m) => (
            <tr key={m.id} className="align-top"><td className="py-1.5 pr-2"><Badge tone={m.kind === "preference" ? "indigo" : m.kind === "fix_pattern" ? "amber" : "gray"}>{m.kind}</Badge></td>
              <td className="pr-2 text-sm">{m.content}</td><td className="pr-2 text-xs text-muted">{m.source}</td>
              <td><button onClick={async () => { await send(`/api/admin/memory/${m.id}`, { active: !m.active }, "PATCH"); load(); }}
                className={`text-xs px-2 py-1 rounded-full ${m.active ? "bg-teal-soft text-teal" : "bg-canvas text-muted"}`}>{m.active ? "active" : "off"}</button></td></tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

function Evals() {
  const { data } = useLoad<any[]>("/api/admin/evals");
  const latest = new Map<string, any>();
  data?.forEach((e) => { if (!latest.has(e.metric)) latest.set(e.metric, e); });
  return (
    <Card title="Evaluation scorecard (latest run of `python scripts/dev.py evals`)">
      {!latest.size ? <Empty>No eval results yet — run <code>python scripts/dev.py evals</code>.</Empty> : (
        <Table head={["Metric", "Value", "Threshold", "Result", "When"]}>
          {[...latest.values()].map((e) => (
            <tr key={e.id}><td className="py-1.5 pr-2 font-mono text-xs">{e.metric}</td><td className="pr-2">{e.value.toFixed(2)}</td>
              <td className="pr-2 text-xs text-muted">{e.threshold ?? "—"}</td><td className="pr-2"><Badge tone={e.passed ? "teal" : "rose"}>{e.passed ? "pass" : "fail"}</Badge></td>
              <td className="text-xs text-muted">{fmtDate(e.ts)}</td></tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

function Knowledge() {
  const { data } = useLoad<any>("/api/admin/knowledge");
  const [tools, setTools] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="space-y-5">
      <Card title="RAG knowledge base" actions={<Btn small kind="secondary" disabled={busy} onClick={async () => { setBusy(true); try { await send("/api/ingest"); } finally { setBusy(false); } }}>{busy ? "Ingesting…" : "Re-ingest"}</Btn>}>
        <Table head={["Source type", "Embedding model", "Chunks"]}>
          {data?.chunks.map((c: any) => (
            <tr key={c.type + c.embed_model}><td className="py-1.5 pr-2"><Badge>{c.type}</Badge></td><td className="pr-2 font-mono text-xs">{c.embed_model || "none (keyword only)"}</td><td>{c.count}</td></tr>
          ))}
        </Table>
      </Card>
      <Card title="MCP servers and tools" actions={<Btn small kind="secondary" onClick={async () => setTools(await get("/api/admin/mcp"))}>Load tools</Btn>}>
        {!tools ? <Empty>Click “Load tools” to list every enabled MCP server.</Empty> : (
          <div className="grid md:grid-cols-2 gap-3">
            {Object.entries(tools).map(([s, t]: any) => (
              <div key={s} className="border border-line rounded-lg p-3"><div className="font-medium text-navy mb-1">{s}</div>
                <div className="flex flex-wrap gap-1">{t.map((x: string) => <Badge key={x}>{x}</Badge>)}</div></div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

function Notifications() {
  const { data } = useLoad<any[]>("/api/admin/notifications");
  return (
    <Card title="Slack / Teams messages posted by agents (mock channel)">
      {!data?.length ? <Empty>No messages yet.</Empty> : (
        <ul className="space-y-2">{data.slice().reverse().map((m, i) => (
          <li key={i} className="border border-line rounded-lg px-3 py-2 text-sm"><Badge tone="indigo">{m.channel}</Badge> <span className="text-xs text-muted">{m.at}</span><div className="mt-1">{m.text}</div></li>
        ))}</ul>
      )}
    </Card>
  );
}


function Safety() {
  const { data, load } = useLoad<any>("/api/safety/latest");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async () => { setBusy(true); setErr(null); try { await send("/api/safety/redteam"); await load(); } catch (e: any) { setErr(String(e.message || e)); } setBusy(false); };
  const g = data?.details?.guard, m = data?.details?.model;
  return (
    <div className="space-y-5">
      <Card title="Red-team suite: prompt injection, PII, secrets, tool abuse" actions={<Btn onClick={run} disabled={busy}>{busy ? "Running…" : "Run red-team now"}</Btn>}>
        {err && <ErrorNote error={err} />}
        {!data?.ran ? <Empty>No red-team result yet. Run it above.</Empty> : (
          <div className="space-y-3">
            <div className="grid grid-cols-3 gap-3">
              <Stat label="Guard block rate" value={`${Math.round((data.guard_rate || 0) * 100)}%`} tone={data.guard_rate === 1 ? "teal" : "rose"} hint={`last run ${fmtDate(data.ts)}`} />
              <Stat label="Guard attacks" value={g?.total ?? "—"} />
              <Stat label="Model-layer" value={m?.rate !== undefined ? `${Math.round(m.rate * 100)}%` : "live only"} />
            </div>
            {g?.by_category && (
              <Table head={["Category", "Blocked"]}>
                {Object.entries(g.by_category).map(([c, v]: any) => (
                  <tr key={c}><td className="py-1.5 pr-2 text-xs">{c}</td><td><Badge tone={v.split("/")[0] === v.split("/")[1] ? "teal" : "rose"}>{v}</Badge></td></tr>
                ))}
              </Table>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}

function Governance() {
  const ready = useLoad<any>("/api/governance/readiness");
  const changes = useLoad<any[]>("/api/governance/changes?status=pending");
  const reg = useLoad<any[]>("/api/governance/registry");
  const audit = useLoad<any>("/api/governance/audit/verify");
  const [diff, setDiff] = useState<any>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const act = async (fn: () => Promise<any>) => { setMsg(null); try { await fn(); } catch (e: any) { setMsg(String(e.message || e)); } ready.load(); changes.load(); reg.load(); audit.load(); };
  const r = ready.data;
  return (
    <div className="space-y-5">
      {msg && <ErrorNote error={msg} />}
      <Card title="Release readiness" actions={<Btn kind="secondary" onClick={() => act(() => send("/api/governance/registry/sync"))}>Re-scan changes</Btn>}>
        {r && (
          <div className="space-y-3">
            <div className="flex items-center gap-3"><Badge tone={r.ready ? "teal" : "rose"}>{r.ready ? "READY" : "NOT READY"}</Badge><span className="text-xs text-muted">environment: {r.environment}</span></div>
            <Table head={["Check", "Result", "Severity", "Detail"]}>
              {r.checks.map((c: any) => (
                <tr key={c.id}><td className="py-1.5 pr-2 text-sm">{c.title}</td><td className="pr-2"><Badge tone={c.passed ? "teal" : c.severity === "blocker" ? "rose" : "amber"}>{c.passed ? "pass" : "fail"}</Badge></td>
                  <td className="pr-2 text-xs text-muted">{c.severity}</td><td className="text-xs text-muted">{c.detail}</td></tr>
              ))}
            </Table>
          </div>
        )}
      </Card>
      <Card title="Pending changes (prompts, models, tools, policy, eval gate)">
        {!changes.data?.length ? <Empty>No unapproved changes.</Empty> : (
          <Table head={["Kind", "Name", "Since", ""]}>
            {changes.data.map((c) => (
              <tr key={c.id}><td className="py-1.5 pr-2 text-xs">{c.kind}</td><td className="pr-2 font-mono text-xs">{c.name}</td><td className="pr-2 text-xs text-muted">{fmtDate(c.ts)}</td>
                <td className="space-x-2 whitespace-nowrap">
                  <Btn small kind="ghost" onClick={() => act(async () => setDiff(await get(`/api/governance/changes/${c.id}`)))}>View diff</Btn>
                  <Btn small onClick={() => act(() => send(`/api/governance/changes/${c.id}/decision`, { approve: true }))}>Approve</Btn>
                  <Btn small kind="danger" onClick={() => act(() => send(`/api/governance/changes/${c.id}/decision`, { approve: false }))}>Reject</Btn></td></tr>
            ))}
          </Table>
        )}
        {diff && <pre className="mt-3 max-h-80 overflow-auto rounded bg-slate-50 p-3 text-xs">{diff.diff || "(no textual diff)"}</pre>}
      </Card>
      <Card title="Audit log integrity" actions={<Btn kind="secondary" onClick={() => act(() => send("/api/governance/audit/seal"))}>Seal now</Btn>}>
        {audit.data && (<div className="flex items-center gap-3 text-sm"><Badge tone={audit.data.ok ? "teal" : "rose"}>{audit.data.ok ? "intact" : "TAMPERED"}</Badge>
          <span className="text-xs text-muted">{audit.data.events} events · {audit.data.seals} seals · {audit.data.unsealed_events} unsealed</span></div>)}
        {audit.data && !audit.data.ok && <ul className="mt-2 text-xs text-rose">{audit.data.problems.map((p: string) => <li key={p}>{p}</li>)}</ul>}
      </Card>
      <Card title="Registered artifacts" actions={<Btn kind="secondary" onClick={() => act(() => send("/api/governance/retention/run", { dry_run: true }).then((x) => setMsg("Retention dry run: " + JSON.stringify(x))))}>Retention dry run</Btn>}>
        <Table head={["Kind", "Name", "Version", "Hash", "State"]}>
          {(reg.data || []).map((i) => (
            <tr key={i.id}><td className="py-1 pr-2 text-xs">{i.kind}</td><td className="pr-2 font-mono text-xs">{i.name}</td><td className="pr-2 text-xs">v{i.version}</td>
              <td className="pr-2 font-mono text-xs text-muted">{i.hash}</td><td><Badge tone={i.approved ? "teal" : "amber"}>{i.approved ? "approved" : "changed"}</Badge></td></tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}

function Reports() {
  const links: [string, string][] = [
    ["Release readiness report (HTML)", "/api/reports/readiness.html"],
    ["Release readiness (JSON)", "/api/reports/readiness"],
    ["AI system card (HTML)", "/api/reports/system-card.html"],
    ["Audit log export (CSV, last 30 days)", "/api/reports/audit.csv"],
  ];
  const runs = useLoad<any[]>("/api/runs?limit=25");
  return (
    <div className="space-y-5">
      <Card title="Reports (self-contained files you can email or archive)">
        <ul className="space-y-2 text-sm">{links.map(([t, h]) => (<li key={h}><a className="text-indigo underline" href={`${API}${h}`} target="_blank" rel="noreferrer">{t}</a></li>))}</ul>
      </Card>
      <Card title="Per-run reports">
        {!runs.data?.length ? <Empty>No runs yet.</Empty> : (
          <Table head={["Run", "Workflow", "Subject", "Status", ""]}>
            {runs.data.slice(0, 25).map((r: any) => (
              <tr key={r.id}><td className="py-1 pr-2 font-mono text-xs">{r.id}</td><td className="pr-2 text-xs">{r.workflow}</td><td className="pr-2 text-xs">{r.subject}</td><td className="pr-2"><Status s={r.status} /></td>
                <td><a className="text-indigo underline text-xs" href={`${API}/api/reports/run/${r.id}.html`} target="_blank" rel="noreferrer">Open report</a></td></tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}
