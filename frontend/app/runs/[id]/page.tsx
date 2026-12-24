"use client";
import Link from "next/link";
import { use, useContext, useState } from "react";
import { fmtDate, get } from "../../lib/api";
import { PendingApprovals } from "../../lib/approvals";
import { useMay } from "../../lib/auth";
import { ActiveRuns, retryRun, terminateRun } from "../../lib/runs";
import { useToast } from "../../lib/toast";
import { usePoll } from "../../lib/usePoll";
import { AutomateButton } from "../../components/Automation";
import GatePanel from "../../components/GatePanel";
import RunStepper from "../../components/RunStepper";
import { TypeFilterBar } from "../../components/TypeFilterBar";
import { isNonFunctional, matchesType, TypeFilter } from "../../lib/testTypes";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { BadgeTone, Empty, ErrorNote, Json, PageHeader, SkeletonRows, Stat, Status } from "../../components/qf";

const LIVE = new Set(["running", "waiting_approval"]);

export default function RunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error, reload } = usePoll<any>(`/api/runs/${id}`, 2000, (d) => !d || LIVE.has(d.run.status));
  const [trace, setTrace] = useState<any>(null);
  const [type, setType] = useState<TypeFilter>("all");
  const [terminating, setTerminating] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const admin = useMay("admin_actions");
  const { toast } = useToast();
  const { reload: reloadActiveRuns } = useContext(ActiveRuns);
  const { reload: reloadApprovals } = useContext(PendingApprovals);

  if (!data) return <div><ErrorNote error={error} />{!error && <SkeletonRows rows={6} />}</div>;
  const r = data.run;
  const pending = data.approvals.filter((a: any) => a.status === "pending");
  const analysis = data.agent_runs.find((a: any) => a.agent === "requirements_analyst" && a.output)?.output;
  const critiques = data.agent_runs.filter((a: any) => a.agent === "critic" && a.output).map((a: any) => a.output);
  const summary = r.result?.summary;

  const stop = async () => {
    setTerminating(true);
    try {
      await terminateRun(id);
      toast("Run terminated.", "success");
      await reload();
      reloadActiveRuns();
      reloadApprovals?.();
    } catch (e: any) { toast(e.message, "error"); } finally { setTerminating(false); }
  };

  const retry = async () => {
    setRetrying(true);
    try {
      const res = await retryRun(id);
      toast(`Retrying from ${res.from_step}…`, "success");
      await reload();
      reloadActiveRuns();
    } catch (e: any) { toast(e.message, "error"); } finally { setRetrying(false); }
  };

  return (
    <div>
      <PageHeader kicker={r.workflow.replace(/_/g, " ").replace("triage", "failure sorting")} title={<>{r.subject} {admin && <span className="text-muted-foreground text-base font-normal">· {r.id}</span>}</>}>
        {LIVE.has(r.status) && <Button variant="danger" disabled={terminating} onClick={stop}>{terminating ? "Terminating…" : "Terminate run"}</Button>}
        {["story_to_tests", "automate_story"].includes(r.workflow) && <Link href={`/stories/${r.subject}`}><Button variant="outline">Back to the story</Button></Link>}
        {admin && <Button variant="outline" onClick={async () => setTrace(await get(`/api/runs/${id}/trace`))}>Show trace</Button>}
      </PageHeader>
      <ErrorNote error={error} />
      <RunStepper workflow={r.workflow} status={r.status} currentStep={r.current_step} approvals={data.approvals} result={r.result} />

      <div className="grid grid-cols-2 md:grid-cols-6 gap-3 mb-5">
        <Stat label="Status" value={<Status s={r.status} />} hint={admin ? r.current_step : undefined} />
        {admin && <>
          <Stat label="Agent steps" value={r.steps} />
          <Stat label="Tokens" value={r.tokens.toLocaleString()} />
          <Stat label="Cost" value={`$${r.cost_usd.toFixed(4)}`} />
          <Stat label="LLM calls" value={data.llm.calls} hint={`${data.llm.fallbacks} fallback(s)`} tone={data.llm.fallbacks ? "amber" : "navy"} />
        </>}
        <Stat label="Started" value={<span className="text-sm">{fmtDate(r.started_at)}</span>} />
      </div>
      {r.error && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-rose-soft text-rose px-4 py-2 text-sm">
          <span><b>This did not finish:</b> {r.error}</span>
          {r.status === "failed" && (
            <Button variant="outline" size="sm" disabled={retrying} onClick={retry}>
              {retrying ? "Retrying…" : "Retry failed step"}
            </Button>
          )}
        </div>
      )}
      {r.status === "cancelled" && <div className="mb-5 rounded-lg border border-border bg-muted px-4 py-2 text-sm text-muted-foreground">This run was terminated{r.result?.terminated_by ? ` by ${r.result.terminated_by}` : ""}.</div>}

      {pending.map((a: any) => <GatePanel key={a.id} approvalId={a.id} onDone={reload} />)}
      {r.status === "running" && <div className="mb-5 text-sm text-primary animate-pulse">● Working: {r.current_step}…</div>}

      {r.workflow === "story_to_tests" && r.status === "completed" && <AutomateNext storyKey={r.subject} />}

      {(summary || r.result?.automation || r.result?.pull_request) && (
        <Card className="mb-5"><CardHeader><CardTitle>Outcome</CardTitle></CardHeader><CardContent>
          <div className="flex flex-wrap gap-2 text-sm">
            {Object.entries(summary || {}).filter(([k, v]) => !["lessons_learned", "status_counts"].includes(k) && typeof v !== "object").map(([k, v]) => (
              <Badge key={k} variant="indigo">{k.replace(/_/g, " ")}: {String(v)}</Badge>
            ))}
            {summary?.status_counts && Object.entries(summary.status_counts).map(([k, v]) => <Badge key={k} variant="teal">{k}: {String(v)}</Badge>)}
          </div>
          {summary?.lessons_learned?.length > 0 && (
            <div className="mt-3 text-sm"><b>Learned for next time:</b><ul className="list-disc pl-5">{summary.lessons_learned.map((l: string) => <li key={l}>{l}</li>)}</ul></div>
          )}
          {r.result?.automation && (r.result.automation.result?.ok
            ? <div className="mt-3 text-sm">Automation branch <code>{r.result.automation.branch}</code> ({r.result.automation.result.commit}) · patch: <code className="text-xs">{r.result.automation.result.patch_file}</code></div>
            : <div className="mt-3 text-sm text-rose rounded-lg bg-rose-soft px-3 py-2"><b>The automation branch was not created.</b> {r.result.automation.result?.error ? <>Reason: <code className="text-xs">{String(r.result.automation.result.error)}</code></> : "The tool returned no error text; open Show trace and look at the code.create_branch_with_patch span."}</div>)}
          <PullRequest pr={r.result?.pull_request} />
        </CardContent></Card>
      )}

      <div className="grid lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 space-y-5">
          {analysis && (
            <Card><CardHeader><CardTitle>{`Requirement analysis · ambiguity ${analysis.ambiguity_score}`}</CardTitle></CardHeader><CardContent>
              <div className="text-sm text-muted-foreground mb-2">{analysis.summary}</div>
              <ul className="text-sm space-y-1">
                {analysis.acceptance_criteria.map((a: any) => (
                  <li key={a.ac_id} className="flex gap-2"><Badge variant={a.testable ? "teal" : "rose"}>{a.ac_id} {Math.round(a.score * 100)}%</Badge><span>{a.issue || a.text}</span></li>
                ))}
              </ul>
              {analysis.suggested_acceptance_criteria?.length > 0 && (
                <div className="text-sm mt-3"><b>Suggested ACs:</b> {analysis.suggested_acceptance_criteria.join(" ")}</div>
              )}
            </CardContent></Card>
          )}

          {data.conditions.length > 0 && (
            <Card><CardHeader><CardTitle>{`Test conditions (${data.conditions.length})`}</CardTitle></CardHeader><CardContent>
              <Table><TableHeader><TableRow><TableHead>ID</TableHead><TableHead>Condition</TableHead><TableHead>Type</TableHead><TableHead>Source</TableHead><TableHead>Risk</TableHead></TableRow></TableHeader><TableBody>
                {data.conditions.map((c: any) => (
                  <TableRow key={c.id}><TableCell className="py-1.5 pr-2 font-mono text-xs">{c.code}</TableCell><TableCell className="pr-2">{c.name}</TableCell>
                    <TableCell className="pr-2"><Badge>{c.type}</Badge></TableCell><TableCell className="pr-2 text-xs text-muted-foreground">{c.source}</TableCell>
                    <TableCell><Badge variant={c.risk === "high" ? "rose" : c.risk === "medium" ? "amber" : "gray"}>{c.risk}</Badge></TableCell></TableRow>
                ))}
              </TableBody></Table>
            </CardContent></Card>
          )}

          {data.cases.length > 0 && (
            <Card><CardHeader><CardTitle>{`Test cases (${data.cases.length})`}</CardTitle></CardHeader><CardContent>
              <div className="mb-3"><TypeFilterBar cases={data.cases} value={type} onChange={setType} /></div>
              <Table><TableHeader><TableRow><TableHead>Case</TableHead><TableHead>Title</TableHead><TableHead>Technique</TableHead><TableHead>Covers</TableHead><TableHead>P</TableHead><TableHead>Status</TableHead><TableHead>Library ID</TableHead></TableRow></TableHeader><TableBody>
                {data.cases.filter((c: any) => matchesType(c, type)).map((c: any) => (
                  <TableRow key={c.id} className="align-top">
                    <TableCell className="py-2 pr-2 font-mono text-[11px] text-muted-foreground">{c.case_key}</TableCell>
                    <TableCell className="pr-2"><div className="text-heading">{c.title}</div><div className="text-xs text-muted-foreground mt-0.5">{c.expected}</div>
                      {c.code_refs?.length > 0 && <div className="mt-1 break-all font-mono text-[10px] text-muted-foreground">{c.code_refs.map((r: any) => `${r.path}:${r.start_line}`).join(" · ")}</div>}</TableCell>
                    <TableCell className="pr-2"><Badge variant={isNonFunctional(c) ? "teal" : "indigo"}>{c.technique}</Badge></TableCell>
                    <TableCell className="pr-2 text-xs">{c.covers.join(", ")}</TableCell>
                    <TableCell className="pr-2"><Badge variant={c.priority === "P1" ? "rose" : "gray"}>{c.priority}</Badge></TableCell>
                    <TableCell className="pr-2"><Status s={c.status} /></TableCell>
                    <TableCell className="text-xs font-mono">{c.external_id || "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody></Table>
            </CardContent></Card>
          )}

          {data.datasets.length > 0 && (
            <Card><CardHeader><CardTitle>{`Test data (${data.datasets.length} synthetic datasets)`}</CardTitle></CardHeader><CardContent>
              <div className="grid md:grid-cols-2 gap-3">
                {data.datasets.map((d: any) => (
                  <div key={d.id} className="border border-border rounded-lg p-3">
                    <div className="text-sm font-medium text-heading">{d.ref} · {d.description}</div>
                    <Json data={d.records} max={140} />
                  </div>
                ))}
              </div>
            </CardContent></Card>
          )}

          {data.failures.map((f: any) => (
            <Card key={f.id}><CardHeader><CardTitle>{<>Failure · {f.test_name} <Status s={f.category} /></>}</CardTitle></CardHeader><CardContent>
              <div className="text-sm space-y-2">
                {f.confidence != null && <div>Confidence <b>{Math.round(f.confidence * 100)}%</b> — {f.explanation}</div>}
                {f.action && <div className="text-teal">Action: {f.action}</div>}
                <pre className="text-[11px] bg-muted border border-border rounded-lg p-2 max-h-40 overflow-auto">{f.evidence.error}{"\n"}{f.evidence.log_tail}</pre>
                <div className="text-xs text-muted-foreground">History: {(f.evidence.history || []).join(" → ")} · changed files: {(f.evidence.changed_files || []).join(", ")}</div>
              </div>
            </CardContent></Card>
          ))}
          {data.defects.map((d: any) => (
            <Card key={d.id}><CardHeader><CardTitle>{<>Defect {d.external_id || "(draft)"} · {d.title} <Status s={d.status} /></>}</CardTitle></CardHeader><CardContent>
              <div className="text-sm">{d.body.summary}</div>
            </CardContent></Card>
          ))}
        </div>

        <div className="space-y-5">
          {admin && <Card><CardHeader><CardTitle>Agent timeline</CardTitle></CardHeader><CardContent>
            <ol className="space-y-2">
              {data.agent_runs.map((a: any) => (
                <li key={a.id} className="flex items-center gap-2 text-sm">
                  <span className={`w-2 h-2 rounded-full ${a.status === "ok" ? "bg-teal" : a.status === "error" ? "bg-rose" : "bg-primary"}`} />
                  <span className="flex-1 text-heading">{a.agent.replace(/_/g, " ")}</span>
                  <span className="text-[11px] text-muted-foreground">{a.model_tier} · {(a.tokens_in + a.tokens_out).toLocaleString()} tok · {a.latency_ms} ms</span>
                </li>
              ))}
            </ol>
          </CardContent></Card>}
          {admin && critiques.length > 0 && (
            <Card><CardHeader><CardTitle>{`Critic reflection (${critiques.length} loop${critiques.length > 1 ? "s" : ""})`}</CardTitle></CardHeader><CardContent>
              {critiques.map((c: any, i: number) => (
                <div key={i} className="text-sm mb-3">
                  <div className="flex gap-2 items-center"><Badge variant={c.verdict === "pass" ? "teal" : "amber"}>loop {i + 1}: {c.verdict}</Badge><span className="text-xs text-muted-foreground">score {c.score}</span></div>
                  <div className="text-xs text-muted-foreground mt-1">{c.feedback}</div>
                </div>
              ))}
            </CardContent></Card>
          )}
          <Card><CardHeader><CardTitle>Approvals</CardTitle></CardHeader><CardContent>
            {!data.approvals.length ? <Empty>No approvals yet.</Empty> : (
              <ul className="space-y-1.5 text-sm">
                {data.approvals.map((a: any) => (
                  <li key={a.id} className="flex items-center gap-2"><Status s={a.status} /><span className="flex-1">{a.gate}</span>
                    <span className="text-[11px] text-muted-foreground">{a.decided_by || ""}</span></li>
                ))}
              </ul>
            )}
          </CardContent></Card>
          {data.scripts.length > 0 && (
            <Card><CardHeader><CardTitle>Scripts</CardTitle></CardHeader><CardContent>
              {data.scripts.map((s: any) => (
                <div key={s.id} className="text-sm mb-2"><code className="text-xs">{s.path}</code> <Status s={s.status} />
                  {s.branch && <div className="text-xs text-muted-foreground">branch {s.branch}</div>}</div>
              ))}
            </CardContent></Card>
          )}
        </div>
      </div>

      {trace && (
        <Card className="mt-5"><CardHeader><CardTitle>{`Trace · ${trace.spans.length} spans · ${trace.llm_calls.length} LLM calls`}</CardTitle></CardHeader><CardContent>
          <Table><TableHeader><TableRow><TableHead>Kind</TableHead><TableHead>Span</TableHead><TableHead>Duration</TableHead><TableHead>Details</TableHead></TableRow></TableHeader><TableBody>
            {trace.spans.map((s: any) => (
              <TableRow key={s.id} className="align-top">
                <TableCell className="py-1 pr-2"><Badge variant={({ llm: "indigo", tool: "amber", agent: "teal", retrieval: "gray", workflow: "navy" } as Record<string, BadgeTone>)[s.kind as string] || "gray"}>{s.kind}</Badge></TableCell>
                <TableCell className="pr-2 text-xs font-mono">{s.name}</TableCell>
                <TableCell className="pr-2 text-xs">{s.duration_ms} ms</TableCell>
                <TableCell className="text-[11px] text-muted-foreground">{Object.entries(s.attributes).filter(([k]) => !["top"].includes(k)).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join("  ").slice(0, 220)}</TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
          <div className="mt-4 text-sm font-semibold text-heading">LLM calls (provider · model · fallback)</div>
          <Table><TableHeader><TableRow><TableHead>Agent</TableHead><TableHead>Tier</TableHead><TableHead>Provider/model</TableHead><TableHead>Fallback</TableHead><TableHead>Tokens</TableHead><TableHead>Latency</TableHead></TableRow></TableHeader><TableBody>
            {trace.llm_calls.map((c: any) => (
              <TableRow key={c.id}><TableCell className="py-1 pr-2 text-xs">{c.agent}</TableCell><TableCell className="pr-2 text-xs">{c.tier}</TableCell>
                <TableCell className="pr-2 text-xs font-mono">{c.model}</TableCell>
                <TableCell className="pr-2 text-xs">{c.fallback_used ? <Badge variant="amber" title={c.fallback_reason}>yes</Badge> : "no"}</TableCell>
                <TableCell className="pr-2 text-xs">{c.tokens_in + c.tokens_out}</TableCell><TableCell className="text-xs">{c.latency_ms} ms</TableCell></TableRow>
            ))}
          </TableBody></Table>
        </CardContent></Card>
      )}
    </div>
  );
}

/** After publishing: the one next step is to automate what is still manual. */
function AutomateNext({ storyKey }: { storyKey: string }) {
  const { data } = usePoll<any>("/api/tests", 8000, () => true);
  const mine: any[] = (data?.cases || []).filter((c: any) => c.story?.key === storyKey);
  if (!mine.length) return null;
  const automated = mine.filter((c) => c.automation === "automated").length;
  return (
    <Card className="mb-5"><CardContent className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <div className="font-display text-xl font-extrabold text-heading">Published to the test library</div>
        <p className="text-sm text-muted-foreground">{mine.length} test cases for {storyKey}: {automated} automated, {mine.length - automated} manual.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Link href="/tests" className={buttonVariants({ variant: "outline" })}>View test cases</Link>
        <AutomateButton storyKey={storyKey} cases={mine} />
      </div>
    </CardContent></Card>
  );
}

function PullRequest({ pr }: { pr?: any }) {
  if (!pr) return null;
  if (pr.pr_url) return <div className="mt-2 text-sm">Pull request <a className="text-teal underline" href={pr.pr_url} target="_blank" rel="noreferrer">#{pr.pr_number}</a> {pr.status === "existing" ? "(already open)" : "opened"} from <code>{pr.branch}</code></div>;
  if (pr.status === "rejected") return <div className="mt-2 text-sm text-muted-foreground">Pull request not opened: the push was rejected. The local branch <code>{pr.branch}</code> is kept.</div>;
  if (pr.status === "not_configured") return <div className="mt-2 text-sm text-muted-foreground">{pr.detail}</div>;
  if (pr.status === "skipped") return <div className="mt-2 text-sm text-amber">{pr.detail}</div>;
  if (pr.status === "failed") return <div className="mt-2 text-sm text-rose">Push or pull request failed: {pr.error}</div>;
  return null;
}
