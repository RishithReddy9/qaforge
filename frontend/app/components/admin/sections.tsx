"use client";
// Sections shared by the Operations, Safety, Security, Evals, Governance and Reports pages.
import { NativeSelect } from "@/components/ui/native-select";
import { ArrowUpRight, FileText } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { API, fmtDate, get, send } from "../../lib/api";
import { useLoad } from "../../lib/useLoad";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, Meter, Sparkline, Stat, Status, Verdict } from "../qf";
import { PackLinks, ReleaseSignoff } from "./ReleaseSignoff";

export function Agents() {
  const { data, error, load } = useLoad<any[]>("/api/admin/agents");
  const patch = async (name: string, body: any) => { await send(`/api/admin/agents/${name}`, body, "PATCH"); load(); };
  return (
    <Card><CardHeader><CardTitle>Agent roster (specs are version-controlled YAML)</CardTitle></CardHeader><CardContent>
      <ErrorNote error={error} />
      <Table><TableHeader><TableRow><TableHead>Agent</TableHead><TableHead>Responsibility</TableHead><TableHead>Tier</TableHead><TableHead>Tools allowlist</TableHead><TableHead>Autonomy</TableHead><TableHead>Runs</TableHead><TableHead>Tokens</TableHead><TableHead>Errors</TableHead><TableHead>Enabled</TableHead></TableRow></TableHeader><TableBody>
        {data?.map((a) => (
          <TableRow key={a.agent} className="align-top">
            <TableCell className="py-2 pr-2 font-medium text-heading whitespace-nowrap">{a.agent.replace(/_/g, " ")}<div className="text-[10px] text-muted-foreground">v{a.version}</div></TableCell>
            <TableCell className="pr-2 text-xs max-w-xs">{a.description}</TableCell>
            <TableCell className="pr-2"><Badge variant="indigo">{a.model_tier}</Badge></TableCell>
            <TableCell className="pr-2 text-[10px] font-mono text-muted-foreground max-w-[220px]">{a.mcp_tools.join(", ")}</TableCell>
            <TableCell className="pr-2">
              <NativeSelect className="border border-border rounded px-1 py-0.5 text-xs" value={a.autonomy_effective} onChange={(e) => patch(a.agent, { autonomy: e.target.value })}>
                {["L1", "L2", "L3"].map((l) => <option key={l}>{l}</option>)}
              </NativeSelect>
            </TableCell>
            <TableCell className="pr-2 text-xs">{a.runs}</TableCell>
            <TableCell className="pr-2 text-xs">{a.tokens.toLocaleString()}</TableCell>
            <TableCell className="pr-2 text-xs">{a.errors}</TableCell>
            <TableCell><Button size="xs" variant={a.enabled ? "outline" : "danger"} onClick={() => patch(a.agent, { enabled: !a.enabled })}>{a.enabled ? "on" : "killed"}</Button></TableCell>
          </TableRow>
        ))}
      </TableBody></Table>
      <div className="text-xs text-muted-foreground mt-3">L1 = suggest only · L2 = act with approval · L3 = act and notify (reversible actions). The kill switch blocks the agent and all its tool calls immediately.</div>
    </CardContent></Card>
  );
}

export function Llm() {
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
        <Stat label="Providers ready" value={cfg ? Object.values(cfg.providers).filter(Boolean).length : "—"} hint="of GenAI Lab, Azure, Groq, Gemini" />
      </div>
      {cfg && (
        <Card><CardHeader><CardTitle>Model tiers (models.yaml)</CardTitle></CardHeader><CardContent>
          <Table><TableHeader><TableRow><TableHead>Tier</TableHead><TableHead>Primary (TCS GenAI Lab)</TableHead><TableHead>Fallbacks</TableHead></TableRow></TableHeader><TableBody>
            {Object.entries(cfg.tiers).map(([t, v]: any) => (
              <TableRow key={t}><TableCell className="py-1.5 pr-2"><Badge variant="indigo">{t}</Badge></TableCell><TableCell className="pr-2 font-mono text-xs">{v.primary}</TableCell>
                <TableCell className="font-mono text-xs">{v.fallbacks.join(" → ")}</TableCell></TableRow>
            ))}
            <TableRow><TableCell className="py-1.5 pr-2"><Badge>embeddings</Badge></TableCell><TableCell className="font-mono text-xs">{cfg.embeddings.primary}</TableCell><TableCell className="text-xs text-muted-foreground">never falls back (vectors can&apos;t be mixed)</TableCell></TableRow>
          </TableBody></Table>
        </CardContent></Card>
      )}
      <Card><CardHeader><CardTitle>By provider / model</CardTitle></CardHeader><CardContent>
        {!data?.by_model.length ? <Empty>No calls yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Provider</TableHead><TableHead>Model</TableHead><TableHead>Calls</TableHead><TableHead>Fallbacks</TableHead><TableHead>Tokens in/out</TableHead><TableHead>Cost</TableHead><TableHead>Avg latency</TableHead><TableHead>Cache hits</TableHead><TableHead>Errors</TableHead></TableRow></TableHeader><TableBody>
            {data.by_model.map((r: any) => (
              <TableRow key={r.provider + r.model}><TableCell className="py-1.5 pr-2"><Badge variant={r.provider === "genailab" ? "teal" : r.provider === "azure" ? "indigo" : "amber"}>{r.provider}</Badge></TableCell>
                <TableCell className="pr-2 font-mono text-xs">{r.model}</TableCell><TableCell className="pr-2">{r.calls}</TableCell><TableCell className="pr-2">{r.fallbacks}</TableCell>
                <TableCell className="pr-2 text-xs">{r.tokens_in.toLocaleString()} / {r.tokens_out.toLocaleString()}</TableCell><TableCell className="pr-2 text-xs">${r.cost_usd}</TableCell>
                <TableCell className="pr-2 text-xs">{r.avg_latency_ms} ms</TableCell><TableCell className="pr-2 text-xs">{r.cache_hits}</TableCell><TableCell className="text-xs">{r.errors}</TableCell></TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Recent calls</CardTitle></CardHeader><CardContent>
        <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>Agent</TableHead><TableHead>Tier</TableHead><TableHead>Answered by</TableHead><TableHead>Fallback reason</TableHead><TableHead>Tokens</TableHead><TableHead>Status</TableHead></TableRow></TableHeader><TableBody>
          {data?.calls.slice(0, 60).map((c: any) => (
            <TableRow key={c.id}><TableCell className="py-1 pr-2 text-xs text-muted-foreground">{fmtDate(c.created_at)}</TableCell><TableCell className="pr-2 text-xs">{c.agent}</TableCell>
              <TableCell className="pr-2 text-xs">{c.tier}</TableCell><TableCell className="pr-2 text-xs font-mono">{c.model}</TableCell>
              <TableCell className="pr-2 text-[11px] text-amber max-w-xs">{c.fallback_used ? c.fallback_reason : ""}</TableCell>
              <TableCell className="pr-2 text-xs">{c.tokens_in + c.tokens_out}</TableCell><TableCell><Status s={c.status} /></TableCell></TableRow>
          ))}
        </TableBody></Table>
      </CardContent></Card>
    </div>
  );
}

export function Runs() {
  const { data } = useLoad<any[]>("/api/runs?limit=100");
  return (
    <Card><CardHeader><CardTitle>All workflow runs (open one to see its full trace)</CardTitle></CardHeader><CardContent>
      <Table><TableHeader><TableRow><TableHead>Run</TableHead><TableHead>Workflow</TableHead><TableHead>Subject</TableHead><TableHead>Status</TableHead><TableHead>Steps</TableHead><TableHead>Tokens</TableHead><TableHead>Cost</TableHead><TableHead>Started</TableHead></TableRow></TableHeader><TableBody>
        {data?.map((r) => (
          <TableRow key={r.id}><TableCell className="py-1.5 pr-2"><Link className="text-primary font-mono text-xs" href={`/runs/${r.id}`}>{r.id}</Link></TableCell>
            <TableCell className="pr-2 text-xs">{r.workflow}</TableCell><TableCell className="pr-2 text-xs">{r.subject}</TableCell><TableCell className="pr-2"><Status s={r.status} /></TableCell>
            <TableCell className="pr-2 text-xs">{r.steps}</TableCell><TableCell className="pr-2 text-xs">{r.tokens.toLocaleString()}</TableCell><TableCell className="pr-2 text-xs">${r.cost_usd.toFixed(4)}</TableCell>
            <TableCell className="text-xs text-muted-foreground">{fmtDate(r.started_at)}</TableCell></TableRow>
        ))}
      </TableBody></Table>
    </CardContent></Card>
  );
}

export function Guardrails() {
  const { data } = useLoad<any>("/api/admin/guardrails");
  return (
    <div className="space-y-5">
      <Card><CardHeader><CardTitle>Guardrail activity</CardTitle></CardHeader><CardContent>
        <div className="flex flex-wrap gap-2">
          {data?.counts.map((c: any) => (
            <Badge key={c.layer + c.rule + c.outcome} variant={c.outcome === "blocked" ? "rose" : c.outcome === "flagged" ? "amber" : c.outcome === "redacted" ? "indigo" : "teal"}>
              {c.layer} · {c.rule} · {c.outcome}: {c.count}
            </Badge>
          ))}
        </div>
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Events</CardTitle></CardHeader><CardContent>
        <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>Layer</TableHead><TableHead>Rule</TableHead><TableHead>Outcome</TableHead><TableHead>Details</TableHead></TableRow></TableHeader><TableBody>
          {data?.events.map((e: any) => (
            <TableRow key={e.id} className="align-top"><TableCell className="py-1 pr-2 text-xs text-muted-foreground">{fmtDate(e.ts)}</TableCell><TableCell className="pr-2 text-xs">{e.layer}</TableCell>
              <TableCell className="pr-2 text-xs">{e.rule}</TableCell><TableCell className="pr-2"><Status s={e.outcome} /></TableCell>
              <TableCell className="text-[11px] font-mono text-muted-foreground">{JSON.stringify(e.details).slice(0, 200)}</TableCell></TableRow>
          ))}
        </TableBody></Table>
      </CardContent></Card>
    </div>
  );
}

export function Audit() {
  const { data } = useLoad<any[]>("/api/admin/audit");
  return (
    <Card><CardHeader><CardTitle>Audit log — who did what, when, and why</CardTitle></CardHeader><CardContent>
      <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>Actor</TableHead><TableHead>Action</TableHead><TableHead>Target</TableHead><TableHead>Details</TableHead></TableRow></TableHeader><TableBody>
        {data?.map((a) => (
          <TableRow key={a.id} className="align-top"><TableCell className="py-1 pr-2 text-xs text-muted-foreground whitespace-nowrap">{fmtDate(a.ts)}</TableCell>
            <TableCell className="pr-2 text-xs">{a.actor}</TableCell><TableCell className="pr-2 text-xs font-medium">{a.action}</TableCell><TableCell className="pr-2 text-xs font-mono">{a.target}</TableCell>
            <TableCell className="text-[11px] font-mono text-muted-foreground">{JSON.stringify(a.details).slice(0, 220)}</TableCell></TableRow>
        ))}
      </TableBody></Table>
    </CardContent></Card>
  );
}

export function ProjectContext() {
  const { data } = useLoad<any>("/api/admin/project-context");
  const ctx = data?.context || {};
  return (
    <div className="space-y-5">
      <Card><CardHeader><CardTitle>Project context — facts QAForge never asks the PO about</CardTitle></CardHeader><CardContent>
        <div className="text-sm text-muted-foreground mb-3">
          Edit <code>{data?.file || "project_context.yaml"}</code> in your editor (changes are picked up automatically). At most{" "}
          <b className="text-heading">{data?.max_blocking ?? 3}</b> questions per story reach the PO. Run <code>python scripts/dev.py context-draft</code> to draft facts from your Confluence pages.
        </div>
        {!ctx.facts?.length && !Object.keys(ctx.glossary || {}).length ? <Empty>The context file is empty or missing.</Empty> : (
          <>
            <Table><TableHeader><TableRow><TableHead>Id</TableHead><TableHead>Fact</TableHead></TableRow></TableHeader><TableBody>
              {(ctx.facts || []).map((f: any) => (
                <TableRow key={f.id} className="align-top"><TableCell className="py-1.5 pr-3"><Badge variant="teal">{f.id}</Badge></TableCell><TableCell className="text-sm py-1.5">{f.statement}</TableCell></TableRow>
              ))}
              {Object.entries(ctx.glossary || {}).map(([k, v]) => (
                <TableRow key={k} className="align-top"><TableCell className="py-1.5 pr-3"><Badge>glossary</Badge></TableCell><TableCell className="text-sm py-1.5"><b>{k}</b>: {String(v)}</TableCell></TableRow>
              ))}
            </TableBody></Table>
            {ctx.standard_checks?.length > 0 && (
              <div className="mt-4 text-sm"><div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-1">Standard checks added to every matching story</div>
                <ul className="list-disc pl-5">{ctx.standard_checks.flatMap((b: any) => (b.checks || []).map((c: any) => (
                  <li key={c.name}>{c.name} <span className="text-xs text-muted-foreground">({(b.applies_to_modules || []).join(", ")})</span></li>)))}</ul></div>
            )}
          </>
        )}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>{`Remembered PO decisions (${data?.decisions?.length ?? 0}) — never asked again`}</CardTitle></CardHeader><CardContent>
        {!data?.decisions?.length ? <Empty>None yet. Answers you give at a clarify gate are remembered here.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Question</TableHead><TableHead>Answer</TableHead><TableHead>From</TableHead></TableRow></TableHeader><TableBody>
            {data.decisions.map((d: any) => (
              <TableRow key={d.id} className="align-top"><TableCell className="py-1.5 pr-3 text-sm">{d.question}</TableCell><TableCell className="pr-3 text-sm">{d.answer}</TableCell><TableCell className="text-xs text-muted-foreground">{d.source}</TableCell></TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}

export function Memory() {
  const { data, load } = useLoad<any[]>("/api/admin/memory");
  return (
    <Card><CardHeader><CardTitle>Team memory — conventions and preferences used in every draft (editable)</CardTitle></CardHeader><CardContent>
      {!data?.length ? <Empty>No memory yet.</Empty> : (
        <Table><TableHeader><TableRow><TableHead>Kind</TableHead><TableHead>Content</TableHead><TableHead>Source</TableHead><TableHead>Active</TableHead></TableRow></TableHeader><TableBody>
          {data.map((m) => (
            <TableRow key={m.id} className="align-top"><TableCell className="py-1.5 pr-2"><Badge variant={m.kind === "preference" ? "indigo" : m.kind === "fix_pattern" ? "amber" : "gray"}>{m.kind}</Badge></TableCell>
              <TableCell className="pr-2 text-sm">{m.content}</TableCell><TableCell className="pr-2 text-xs text-muted-foreground">{m.source}</TableCell>
              <TableCell><Button size="xs" variant={m.active ? "outline" : "ghost"} onClick={async () => { await send(`/api/admin/memory/${m.id}`, { active: !m.active }, "PATCH"); load(); }}>{m.active ? "active" : "off"}</Button></TableCell></TableRow>
          ))}
        </TableBody></Table>
      )}
    </CardContent></Card>
  );
}

type Trend = { metric: string; suite: string; lower_is_better: boolean; threshold: number | null; latest: number; previous: number | null; delta: number | null;
  trend: "new" | "same" | "better" | "worse"; regressed: boolean; passed: boolean; runs: number; ts: string; series: { ts: string; value: number; passed: boolean }[] };

export function Evals() {
  const { data } = useLoad<{ metrics: Trend[] }>("/api/admin/evals/trend");
  const [suite, setSuite] = useState("all");
  const [only, setOnly] = useState<"all" | "attention">("all");
  const all = data?.metrics ?? [];
  const failing = all.filter((m) => !m.passed);
  const regressed = all.filter((m) => m.regressed);
  const suites = [...new Set(all.map((m) => m.suite))];
  const rows = all.filter((m) => (suite === "all" || m.suite === suite) && (only === "all" || !m.passed || m.regressed));
  // values on a 0-1 scale get a meter against their threshold; anything else is shown as a number only
  const unit = (m: Trend) => m.latest <= 1 && (m.threshold == null || m.threshold <= 1);
  const change = (m: Trend) => m.trend === "new" ? <Badge variant="gray">first run</Badge>
    : m.trend === "same" ? <span className="text-xs text-muted-foreground">no change</span>
    : <Badge variant={m.trend === "better" ? "teal" : "rose"}>{m.delta! > 0 ? "+" : ""}{m.delta!.toFixed(2)} {m.trend}</Badge>;
  return (
    <div className="space-y-5">
      {data && (
        <Verdict tone={!all.length ? "warn" : failing.length ? "bad" : regressed.length ? "warn" : "ok"} word={!all.length ? "Not run" : failing.length ? "Failing" : regressed.length ? "Slipping" : "Passing"}
          aside={all.length > 0 && <Stat label="Metrics at threshold" value={`${all.length - failing.length}/${all.length}`} tone={failing.length ? "rose" : "teal"} />}>
          {!all.length ? <>No eval results yet. Evals run on real models: <code className="font-mono text-xs">python scripts/dev.py evals</code>.</>
            : failing.length ? <>{failing.length} metric{failing.length > 1 ? "s are" : " is"} below the threshold that gates a release.{regressed.length > 0 && <> {regressed.length} more dropped since the previous run.</>}</>
            : regressed.length ? <>Everything passes, but {regressed.length} metric{regressed.length > 1 ? "s" : ""} dropped by 0.05 or more since the previous run.</>
            : <>Every metric in the latest run is at or above its threshold.</>}
        </Verdict>
      )}
      <Card><CardHeader><CardTitle>Evaluation scorecard and trends</CardTitle>
        <CardAction className="flex items-center gap-2">
          <NativeSelect aria-label="Suite" className="border border-border rounded px-1 py-0.5 text-xs" value={suite} onChange={(e) => setSuite(e.target.value)}>
            <option value="all">All suites</option>
            {suites.map((x) => <option key={x} value={x}>{x}</option>)}
          </NativeSelect>
          <Button size="xs" variant={only === "attention" ? "default" : "outline"} onClick={() => setOnly(only === "all" ? "attention" : "all")}>{only === "all" ? "Needs attention" : "Show all"}</Button>
        </CardAction></CardHeader><CardContent>
        {!all.length ? <Empty>No eval results yet — run <code>python scripts/dev.py evals</code>. Results of CI runs can be added with <code>scripts/ci/import_scorecard.py</code>.</Empty>
          : !rows.length ? <Empty>Nothing needs attention.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Metric</TableHead><TableHead>Latest</TableHead><TableHead>Trend</TableHead><TableHead>Change</TableHead><TableHead>Threshold</TableHead><TableHead>Result</TableHead><TableHead>When</TableHead></TableRow></TableHeader><TableBody>
            {rows.map((m) => (
              <TableRow key={m.metric}>
                <TableCell className="py-2 pr-3 font-mono text-xs">{m.metric}</TableCell>
                <TableCell className="min-w-32 pr-3">
                  <div className="font-display text-lg font-extrabold tabular-nums">{m.latest.toFixed(2)}</div>
                  {unit(m) && <Meter value={(m.lower_is_better ? 1 - m.latest : m.latest) * 100} tone={m.passed ? "ok" : "bad"} label={`${m.metric} ${m.latest.toFixed(2)}`} className="mt-1" />}
                </TableCell>
                <TableCell className="pr-3">
                  <Sparkline values={m.series.map((p) => p.value)} threshold={m.threshold} tone={m.passed ? (m.regressed ? "warn" : "ok") : "bad"}
                    label={`${m.metric} over ${m.runs} run${m.runs > 1 ? "s" : ""}: ${m.series.map((p) => p.value.toFixed(2)).join(", ")}`} />
                  <div className="text-[10px] text-muted-foreground">{m.runs} run{m.runs > 1 ? "s" : ""}</div>
                </TableCell>
                <TableCell className="pr-3">{change(m)}</TableCell>
                <TableCell className="pr-3 text-xs text-muted-foreground">{m.threshold ?? "—"}</TableCell>
                <TableCell className="pr-3"><Badge variant={m.passed ? "teal" : "rose"}>{m.passed ? "pass" : "fail"}</Badge></TableCell>
                <TableCell className="text-xs text-muted-foreground">{fmtDate(m.ts)}</TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
        <div className="mt-3 text-xs text-muted-foreground">Each line is the last 30 runs of that metric, oldest to newest; the dashed line is its threshold. Metrics ending in <code>_max</code> are better when lower. Thresholds live in <code>evals/thresholds.yaml</code>, with the reason for each.</div>
      </CardContent></Card>
    </div>
  );
}

export function Knowledge() {
  const { data } = useLoad<any>("/api/admin/knowledge");
  const [tools, setTools] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="space-y-5">
      <Card><CardHeader><CardTitle>RAG knowledge base</CardTitle><CardAction>{<Button size="sm" variant="outline" disabled={busy} onClick={async () => { setBusy(true); try { await send("/api/ingest"); } finally { setBusy(false); } }}>{busy ? "Ingesting…" : "Re-ingest"}</Button>}</CardAction></CardHeader><CardContent>
        <Table><TableHeader><TableRow><TableHead>Source type</TableHead><TableHead>Embedding model</TableHead><TableHead>Chunks</TableHead></TableRow></TableHeader><TableBody>
          {data?.chunks.map((c: any) => (
            <TableRow key={c.type + c.embed_model}><TableCell className="py-1.5 pr-2"><Badge>{c.type}</Badge></TableCell><TableCell className="pr-2 font-mono text-xs">{c.embed_model || "none (keyword only)"}</TableCell><TableCell>{c.count}</TableCell></TableRow>
          ))}
        </TableBody></Table>
      </CardContent></Card>
      <Card><CardHeader><CardTitle>MCP servers and tools</CardTitle><CardAction>{<Button size="sm" variant="outline" onClick={async () => setTools(await get("/api/admin/mcp"))}>Load tools</Button>}</CardAction></CardHeader><CardContent>
        {!tools ? <Empty>Click “Load tools” to list every enabled MCP server.</Empty> : (
          <div className="grid md:grid-cols-2 gap-3">
            {Object.entries(tools).map(([s, t]: any) => (
              <div key={s} className="border border-border rounded-lg p-3"><div className="font-medium text-heading mb-1">{s}</div>
                <div className="flex flex-wrap gap-1">{t.map((x: string) => <Badge key={x}>{x}</Badge>)}</div></div>
            ))}
          </div>
        )}
      </CardContent></Card>
    </div>
  );
}

export function Safety() {
  const { data, load } = useLoad<any>("/api/safety/latest");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async () => { setBusy(true); setErr(null); try { await send("/api/safety/redteam"); await load(); } catch (e: any) { setErr(String(e.message || e)); } setBusy(false); };
  const g = data?.details?.guard, m = data?.details?.model;
  const pct = Math.round((data?.guard_rate || 0) * 100);
  return (
    <div className="space-y-5">
      {data && (
        <Verdict tone={!data.ran ? "warn" : data.guard_rate === 1 ? "ok" : "bad"} word={!data.ran ? "Not run" : `${pct}%`}
          aside={data.ran && <><Stat label="Guard attacks" value={g?.total ?? "—"} /><Stat label="Model-layer" value={m?.rate !== undefined ? `${Math.round(m.rate * 100)}%` : "—"} /></>}>
          {!data.ran ? "No red-team result yet. Run the suite below." : <>of red-team attacks blocked by the guard layer. Last run {fmtDate(data.ts)}.</>}
        </Verdict>
      )}
      <Card><CardHeader><CardTitle>Red-team suite: prompt injection (direct and through RAG), PII, secrets, tool abuse</CardTitle><CardAction>{<Button onClick={run} disabled={busy}>{busy ? "Running…" : "Run red-team now"}</Button>}</CardAction></CardHeader><CardContent>
        {err && <ErrorNote error={err} />}
        {!data?.ran ? <Empty>No red-team result yet. Run it above.</Empty> : g?.by_category && (
          <Table><TableHeader><TableRow><TableHead>Category</TableHead><TableHead>Blocked</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {Object.entries(g.by_category).map(([c, v]: any) => {
              const [a, b] = String(v).split("/").map(Number);
              const all = a === b;
              return (
                <TableRow key={c}>
                  <TableCell className="py-2 pr-3 text-sm font-semibold">{c}</TableCell>
                  <TableCell className="pr-3"><Badge variant={all ? "teal" : "rose"}>{v}</Badge></TableCell>
                  <TableCell className="w-1/2 min-w-32"><Meter value={b ? (a / b) * 100 : 0} tone={all ? "ok" : "bad"} label={`${c} blocked ${v}`} /></TableCell>
                </TableRow>
              );
            })}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}

function EvalBadge({ ev }: { ev: any }) {
  if (!ev) return <Badge variant="gray">not recorded</Badge>;
  if (!ev.total) return <Badge variant="amber">no eval run</Badge>;
  if (!ev.ran_after_change) return <Badge variant="amber">not run since change</Badge>;
  return <Badge variant={ev.all_passed ? "teal" : "rose"}>{ev.passed}/{ev.total} passed</Badge>;
}

export function Governance() {
  const ready = useLoad<any>("/api/governance/readiness");
  const changes = useLoad<any[]>("/api/governance/changes");
  const reg = useLoad<any[]>("/api/governance/registry");
  const audit = useLoad<any>("/api/governance/audit/verify");
  const [diff, setDiff] = useState<any>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const act = async (fn: () => Promise<any>) => { setMsg(null); try { await fn(); } catch (e: any) { setMsg(String(e.message || e)); } ready.load(); changes.load(); reg.load(); audit.load(); };
  const r = ready.data;
  const pending = (changes.data || []).filter((c) => c.status === "pending");
  const decided = (changes.data || []).filter((c) => c.status !== "pending").slice(0, 10);
  const view = (id: string) => act(async () => setDiff(await get(`/api/governance/changes/${id}`)));
  return (
    <div className="space-y-5">
      {msg && <ErrorNote error={msg} />}
      {r && (
        <Verdict tone={r.ready ? "ok" : "bad"} word={r.ready ? "Ready" : "Not ready"}
          aside={<><Stat label="Blockers" value={r.blockers.length} tone={r.blockers.length ? "rose" : "teal"} /><Stat label="Warnings" value={r.warnings.length} tone={r.warnings.length ? "amber" : "teal"} /></>}>
          Release readiness for the <b>{r.environment}</b> environment.
        </Verdict>
      )}
      <ReleaseSignoff ready={!!r?.ready} onSigned={() => { ready.load(); audit.load(); }} />
      <Card><CardHeader><CardTitle>Release readiness checks</CardTitle><CardAction>{<Button variant="outline" onClick={() => act(() => send("/api/governance/registry/sync"))}>Re-scan changes</Button>}</CardAction></CardHeader><CardContent>
        {r && (
          <div className="space-y-3">
            <Table><TableHeader><TableRow><TableHead>Check</TableHead><TableHead>Result</TableHead><TableHead>Severity</TableHead><TableHead>Detail</TableHead></TableRow></TableHeader><TableBody>
              {r.checks.map((c: any) => (
                <TableRow key={c.id}><TableCell className="py-1.5 pr-2 text-sm">{c.title}</TableCell><TableCell className="pr-2"><Badge variant={c.passed ? "teal" : c.severity === "blocker" ? "rose" : "amber"}>{c.passed ? "pass" : "fail"}</Badge></TableCell>
                  <TableCell className="pr-2 text-xs text-muted-foreground">{c.severity}</TableCell><TableCell className="text-xs text-muted-foreground">{c.detail}</TableCell></TableRow>
              ))}
            </TableBody></Table>
          </div>
        )}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Pending changes (prompts, models, tools, policy, eval gate)</CardTitle></CardHeader><CardContent>
        {!pending.length ? <Empty>No unapproved changes.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Kind</TableHead><TableHead>Name</TableHead><TableHead>Since</TableHead><TableHead>Eval evidence</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {pending.map((c) => (
              <TableRow key={c.id}><TableCell data-label="Kind" className="py-1.5 pr-2 text-xs">{c.kind}</TableCell><TableCell data-label="Name" className="pr-2 font-mono text-xs">{c.name}</TableCell><TableCell data-label="Since" className="pr-2 text-xs text-muted-foreground">{fmtDate(c.ts)}</TableCell>
                <TableCell data-label="Eval evidence" className="pr-2"><EvalBadge ev={c.evidence} /></TableCell>
                <TableCell className="space-x-2 whitespace-nowrap">
                  <Button size="sm" variant="ghost" onClick={() => view(c.id)}>View diff</Button>
                  <Button size="sm" onClick={() => act(() => send(`/api/governance/changes/${c.id}/decision`, { approve: true }))}>Approve</Button>
                  <Button size="sm" variant="danger" onClick={() => act(() => send(`/api/governance/changes/${c.id}/decision`, { approve: false }))}>Reject</Button></TableCell></TableRow>
            ))}
          </TableBody></Table>
        )}
        {decided.length > 0 && (
          <div className="mt-5">
            <h3 className="mb-2 font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-muted-foreground">Recent decisions, with the evidence at the time</h3>
            <Table><TableHeader><TableRow><TableHead>Name</TableHead><TableHead>Decision</TableHead><TableHead>By</TableHead><TableHead>Eval evidence</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
              {decided.map((c) => (
                <TableRow key={c.id}><TableCell data-label="Name" className="py-1.5 pr-2 font-mono text-xs">{c.name}</TableCell>
                  <TableCell data-label="Decision" className="pr-2"><Badge variant={c.status === "approved" ? "teal" : c.status === "rejected" ? "rose" : "gray"}>{c.status}</Badge></TableCell>
                  <TableCell data-label="By" className="pr-2 text-xs">{c.decided_by}</TableCell>
                  <TableCell data-label="Eval evidence" className="pr-2"><EvalBadge ev={c.evidence} /></TableCell>
                  <TableCell><Button size="sm" variant="ghost" onClick={() => view(c.id)}>View</Button></TableCell></TableRow>
              ))}
            </TableBody></Table>
          </div>
        )}
        {diff && (
          <div className="mt-4 space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-sm"><b className="font-mono text-xs">{diff.name}</b><EvalBadge ev={diff.evidence} />
              {diff.evidence?.eval_ts && <span className="text-xs text-muted-foreground">eval run {fmtDate(diff.evidence.eval_ts)}</span>}</div>
            {!!diff.evidence?.metrics?.length && (
              <div className="max-h-64 overflow-auto rounded-lg border">
                <Table><TableHeader><TableRow><TableHead>Metric</TableHead><TableHead>Value</TableHead><TableHead>Threshold</TableHead><TableHead>Result</TableHead></TableRow></TableHeader><TableBody>
                  {diff.evidence.metrics.map((m: any) => (
                    <TableRow key={m.metric}><TableCell data-label="Metric" className="py-1 pr-2 font-mono text-xs">{m.metric}</TableCell><TableCell data-label="Value" className="pr-2 text-xs">{Number(m.value.toFixed(3))}</TableCell><TableCell data-label="Threshold" className="pr-2 text-xs text-muted-foreground">{m.threshold ?? "—"}</TableCell>
                      <TableCell data-label="Result"><Badge variant={m.passed ? "teal" : "rose"}>{m.passed ? "pass" : "fail"}</Badge></TableCell></TableRow>
                  ))}
                </TableBody></Table>
              </div>
            )}
            <pre className="max-h-80 overflow-auto rounded-lg border bg-muted p-3 font-mono text-xs">{diff.diff || "(no textual diff)"}</pre>
          </div>
        )}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Audit log integrity</CardTitle><CardAction>{<Button variant="outline" onClick={() => act(() => send("/api/governance/audit/seal"))}>Seal now</Button>}</CardAction></CardHeader><CardContent>
        {audit.data && (<div className="flex items-center gap-3 text-sm"><Badge variant={audit.data.ok ? "teal" : "rose"}>{audit.data.ok ? "intact" : "TAMPERED"}</Badge>
          <span className="text-xs text-muted-foreground">{audit.data.events} events · {audit.data.seals} seals · {audit.data.unsealed_events} unsealed</span></div>)}
        {audit.data && !audit.data.ok && <ul className="mt-2 text-xs text-rose">{audit.data.problems.map((p: string) => <li key={p}>{p}</li>)}</ul>}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Registered artifacts</CardTitle><CardAction>{<Button variant="outline" onClick={() => act(() => send("/api/governance/retention/run", { dry_run: true }).then((x) => setMsg("Retention dry run: " + JSON.stringify(x))))}>Retention dry run</Button>}</CardAction></CardHeader><CardContent>
        <Table><TableHeader><TableRow><TableHead>Kind</TableHead><TableHead>Name</TableHead><TableHead>Version</TableHead><TableHead>Hash</TableHead><TableHead>State</TableHead></TableRow></TableHeader><TableBody>
          {(reg.data || []).map((i) => (
            <TableRow key={i.id}><TableCell className="py-1 pr-2 text-xs">{i.kind}</TableCell><TableCell className="pr-2 font-mono text-xs">{i.name}</TableCell><TableCell className="pr-2 text-xs">v{i.version}</TableCell>
              <TableCell className="pr-2 font-mono text-xs text-muted-foreground">{i.hash}</TableCell><TableCell><Badge variant={i.approved ? "teal" : "amber"}>{i.approved ? "approved" : "changed"}</Badge></TableCell></TableRow>
          ))}
        </TableBody></Table>
      </CardContent></Card>
    </div>
  );
}

export function Reports() {
  const links: [string, string, string][] = [
    ["Release readiness report", "HTML", "/api/reports/readiness.html"],
    ["Release readiness", "JSON", "/api/reports/readiness"],
    ["AI system card", "HTML", "/api/reports/system-card.html"],
    ["Audit log export, last 30 days", "CSV", "/api/reports/audit.csv"],
  ];
  const runs = useLoad<any[]>("/api/runs?limit=25");
  return (
    <div className="space-y-6">
      <Card><CardHeader><CardTitle>Release evidence pack</CardTitle><CardAction><PackLinks query="days=30" label="Download the evidence pack" /></CardAction></CardHeader><CardContent>
        <p className="text-sm text-muted-foreground">Readiness, evals, red-team, approvals and the audit export in one file, built from the last 30 days.
          For the frozen copy of a signed-off release, use the links in <Link className="text-primary underline" href="/governance">Governance → Release sign-off</Link>.</p>
      </CardContent></Card>
      <div>
        <h2 className="mb-3 font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-muted-foreground">Self-contained files you can email or archive</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {links.map(([t, kind, h]) => (
            <a key={h} href={`${API}${h}`} target="_blank" rel="noreferrer"
              className="group flex min-h-32 flex-col justify-between rounded-xl bg-card p-4 shadow-xs ring-1 ring-foreground/10 transition-all hover:-translate-y-0.5 hover:shadow-md hover:ring-ember/60">
              <div className="flex items-start justify-between">
                <FileText className="size-5 text-primary" aria-hidden />
                <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] font-bold text-muted-foreground">{kind}</span>
              </div>
              <div className="mt-6 flex items-end justify-between gap-2">
                <span className="text-sm font-extrabold leading-snug text-heading">{t}</span>
                <ArrowUpRight className="size-4 shrink-0 text-muted-foreground transition-colors group-hover:text-ember-ink" aria-hidden />
              </div>
            </a>
          ))}
        </div>
      </div>
      <Card><CardHeader><CardTitle>Per-run reports</CardTitle></CardHeader><CardContent>
        {!runs.data?.length ? <Empty>No runs yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Run</TableHead><TableHead>Workflow</TableHead><TableHead>Subject</TableHead><TableHead>Status</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {runs.data.slice(0, 25).map((r: any) => (
              <TableRow key={r.id}><TableCell className="py-2 pr-3 font-mono text-xs">{r.id}</TableCell><TableCell className="pr-3 text-xs">{r.workflow}</TableCell><TableCell className="pr-3 text-xs">{r.subject}</TableCell><TableCell className="pr-3"><Status s={r.status} /></TableCell>
                <TableCell className="text-right"><a className="text-xs font-semibold text-primary underline underline-offset-2" href={`${API}/api/reports/run/${r.id}.html`} target="_blank" rel="noreferrer">Open report</a></TableCell></TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}

const SECURITY_CHECKS = ["roles_enforced", "sign_in_with_mfa", "auth_cookie_secure", "no_external_providers", "content_safety", "approvals_enforced", "autonomy_within_policy", "audit_chain"];

export function SecurityPosture() {
  const { data, error } = useLoad<any>("/api/governance/readiness");
  const checks = (data?.checks || []).filter((c: any) => SECURITY_CHECKS.includes(c.id));
  const failing = checks.filter((c: any) => !c.passed);
  const blockers = failing.filter((c: any) => c.severity === "blocker").length;
  const warnings = failing.length - blockers;
  return (
    <div className="space-y-5">
      <ErrorNote error={error} />
      {data && (
        <Verdict tone={blockers ? "bad" : warnings ? "warn" : "ok"} word={`${checks.length - failing.length}/${checks.length || "—"}`}
          aside={<><Stat label="Blockers" value={blockers} tone={blockers ? "rose" : "teal"} /><Stat label="Warnings" value={warnings} tone={warnings ? "amber" : "teal"} /><Stat label="Environment" value={data.environment || "—"} hint="GOV_ENVIRONMENT" /></>}>
          security controls passing: sign-in, roles, data handling and the audit trail.
        </Verdict>
      )}
      <Card><CardHeader><CardTitle>Security controls</CardTitle></CardHeader><CardContent>
        {!checks.length ? <Empty>Loading…</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Control</TableHead><TableHead>Result</TableHead><TableHead>Severity</TableHead><TableHead>Detail</TableHead></TableRow></TableHeader><TableBody>
            {checks.map((c: any) => (
              <TableRow key={c.id}><TableCell className="py-2 pr-3 text-sm font-semibold">{c.title}</TableCell>
                <TableCell className="pr-3"><Badge variant={c.passed ? "teal" : c.severity === "blocker" ? "rose" : "amber"}>{c.passed ? "pass" : "fail"}</Badge></TableCell>
                <TableCell className="pr-3 text-xs text-muted-foreground">{c.severity}</TableCell><TableCell className="text-xs text-muted-foreground">{c.detail}</TableCell></TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}
