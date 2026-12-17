"use client";
import { TypeFilterBar } from "./TypeFilterBar";
import { isNonFunctional, matchesType, TypeFilter } from "../lib/testTypes";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { NativeSelect } from "@/components/ui/native-select";
import { useEffect, useState } from "react";
import { currentUser, get, send } from "../lib/api";
import { useToast } from "../lib/toast";
import DiffView from "./DiffView";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Json } from "./qf";
import { useAuth } from "../lib/auth";

type Props = { approvalId: string; onDone: () => void };

export default function GatePanel({ approvalId, onDone }: Props) {
  const [a, setA] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const { toast } = useToast();
  useEffect(() => { get(`/api/approvals/${approvalId}`).then(setA).catch(() => {}); }, [approvalId]);
  if (!a) return <div className="mb-5 rounded-xl border border-amber/40 bg-amber-soft/50 px-5 py-4 text-sm text-amber">Loading the approval…</div>;

  const decide = async (body: any) => {
    setBusy(true);
    try {
      await send(`/api/approvals/${approvalId}/decide`, { ...body, user: currentUser() });
      toast(body.status === "rejected" || body.approve === false ? "Rejected. Nothing will be changed." : "Saved. Work continues.", "success");
      onDone();
    } catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };

  const readOnly = a.can_decide === false && a.status === "pending";
  const title = <span className="flex items-center gap-2"><Badge variant="amber">Approval needed</Badge>{a.title}</span>;
  return (
    <Card className="border-amber/50 ring-2 ring-amber/20 mb-5"><CardHeader><CardTitle>{title}</CardTitle></CardHeader><CardContent>
      {a.request && !readOnly && (
        <div className="mb-3 rounded-lg bg-primary-soft text-primary text-sm px-3 py-2">
          <b>{a.request.by}</b> asked for your approval{a.request.note ? <>: “{a.request.note}”</> : "."} Review the change below, then approve or reject.
        </div>
      )}
      {readOnly && <RequestBar a={a} onSent={() => get(`/api/approvals/${approvalId}`).then(setA)} />}
      <fieldset disabled={readOnly} className="min-w-0 border-0 p-0 m-0">
      {a.gate === "clarify" && <Clarify a={a} busy={busy} decide={decide} />}
      {a.gate === "review" && <Review a={a} busy={busy} decide={decide} />}
      {a.gate === "automation" && <Automation a={a} busy={busy} decide={decide} />}
      {a.gate === "bug" && <Bug a={a} busy={busy} decide={decide} />}
      {a.gate === "heal" && <Heal a={a} busy={busy} decide={decide} />}
      {a.gate === "quarantine" && <Quarantine a={a} busy={busy} decide={decide} />}
      {a.gate === "analysis_comment" && <AnalysisComment a={a} busy={busy} decide={decide} />}
      {a.gate === "publish_pr" && <PublishPr a={a} busy={busy} decide={decide} />}
      {a.gate === "low_confidence" && <LowConfidence a={a} busy={busy} decide={decide} />}
      </fieldset>
    </CardContent></Card>
  );
}

type GP = { a: any; busy: boolean; decide: (b: any) => void };

function Clarify({ a, busy, decide }: GP) {
  const p = a.payload;
  const [ans, setAns] = useState<Record<string, string>>({});
  const questions: any[] = p.questions || [];
  const st = p.question_stats || {};
  const assumptions: any[] = p.assumptions || [];
  const open = assumptions.filter((x) => x.status === "open");
  const resolved = assumptions.filter((x) => x.status === "resolved");
  const answers = () => Object.entries(ans).filter(([, v]) => v.trim()).map(([id, answer]) => ({ id, answer }));
  return (
    <div className="space-y-4 text-sm">
      {p.injection_warnings?.length > 0 && (
        <div className="rounded-lg bg-rose-soft text-rose px-3 py-2">
          <b>Guardrail:</b> possible prompt injection in the ticket was detected and ignored.
          <ul className="list-disc pl-5 mt-1">{p.injection_warnings.map((w: string) => <li key={w}>{w}</li>)}</ul>
        </div>
      )}
      <div className="text-muted-foreground">
        How unclear the story is (0 to 1): <b className="text-heading">{p.ambiguity_score}</b>.
        {st.raised != null && (
          <> QAForge considered <b className="text-heading">{st.raised}</b> questions and only needs you for <b className="text-heading">{st.asked}</b>:{" "}
            {st.from_context + st.from_decisions + st.from_knowledge_base} were answered from the project context, earlier decisions or documents
            {st.demoted ? `, ${st.demoted} assumed` : ""}.</>
        )}
      </div>
      {p.new_code && (
        <div className="text-xs text-muted-foreground">
          {p.new_code.available ? <>New code read from <code>{p.new_code.ref}</code> at commit <code>{String(p.new_code.sha || "").slice(0, 10)}</code>.</> : "New code not available, so the story and the code are not compared."}
        </div>
      )}
      {p.mismatches?.length > 0 && (
        <div className="rounded-lg bg-amber-soft px-3 py-2">
          <div className="font-semibold text-amber mb-1">Story vs code mismatch</div>
          {p.mismatches.map((m: any, i: number) => (
            <div key={i}><b>{m.description}</b> — story: “{m.story_says}”, code: <code>{m.code_says}</code> ({m.code_ref})</div>
          ))}
        </div>
      )}
      {questions.length > 0 && (
        <div className="space-y-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Needs your answer</div>
          {questions.map((q: any) => (
            <div key={q.id}>
              <div className="font-medium text-heading">{q.id}. {q.question}</div>
              <div className="text-xs text-muted-foreground mb-1">{q.why}{q.assumed_answer ? ` · if unanswered we assume: ${q.assumed_answer}` : ""}</div>
              <Input className="w-full border border-border rounded-lg px-3 py-1.5" placeholder="Product owner’s answer…"
                value={ans[q.id] || ""} onChange={(e) => setAns({ ...ans, [q.id]: e.target.value })} />
            </div>
          ))}
        </div>
      )}
      {open.length > 0 && (
        <div className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Assumed — tests will use these unless you correct them (optional)</div>
          {open.map((x: any) => (
            <div key={x.id} className="rounded-lg bg-muted px-3 py-2">
              <div className="text-xs text-muted-foreground">{x.id} · {x.question}</div>
              <div className="text-[13px] mb-1">{x.statement}</div>
              <Input className="w-full border border-border rounded-lg px-3 py-1" placeholder="Correct this assumption (leave empty to accept)…"
                value={ans[x.id] || ""} onChange={(e) => setAns({ ...ans, [x.id]: e.target.value })} />
            </div>
          ))}
        </div>
      )}
      {resolved.length > 0 && (
        <details className="rounded-lg border border-border px-3 py-2">
          <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Already answered by the project ({resolved.length}) — not asked
          </summary>
          <ul className="mt-2 space-y-1.5">
            {resolved.map((x: any) => (
              <li key={x.id} className="text-[13px]"><Badge variant="teal">{x.source}</Badge> <span className="text-muted-foreground">{x.question}</span><br />{x.statement}</li>
            ))}
          </ul>
        </details>
      )}
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => decide({ status: "answered", answers: answers() })}>{questions.length ? "Submit & continue" : "Continue"}</Button>
        {questions.length > 0 && <Button variant="outline" disabled={busy} onClick={() => decide({ status: "answered", proceed_with_assumptions: true, answers: answers() })}>Skip unanswered — proceed with labelled assumptions</Button>}
      </div>
    </div>
  );
}

function Review({ a, busy, decide }: GP) {
  const crit = a.payload.critique || {};
  const [dec, setDec] = useState<Record<string, any>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const [more, setMore] = useState("");
  const [type, setType] = useState<TypeFilter>("all");          // only changes what is shown; every case keeps its decision
  const set = (k: string, v: any) => setDec({ ...dec, [k]: { ...(dec[k] || {}), ...v } });
  const cases: any[] = a.cases || [];
  const visible = cases.filter((c) => matchesType(c, type));
  const counts = cases.reduce((acc, c) => { const d = dec[c.case_key]?.decision || "pending"; acc[d] = (acc[d] || 0) + 1; return acc; }, {} as any);
  const allApproved = visible.length > 0 && visible.every((c) => dec[c.case_key]?.decision === "approve");
  const allRejected = visible.length > 0 && visible.every((c) => dec[c.case_key]?.decision === "reject");
  const setAll = (decision: "approve" | "reject") => {
    setDec((prev) => {
      const next = { ...prev };
      for (const c of visible) {
        next[c.case_key] = decision === "reject" ? { ...(next[c.case_key] || {}), decision: "reject" } : { decision: "approve" };
      }
      return next;
    });
    setEditing(null);
  };
  const approvedCount = (counts.approve || 0) + (counts.edit || 0);
  const rejectOnly = approvedCount === 0 && (counts.reject || 0) > 0;

  return (
    <div className="space-y-4 text-sm">
      <div className="grid md:grid-cols-3 gap-3">
        <div className="rounded-lg bg-muted px-3 py-2"><div className="text-xs text-muted-foreground">Critic verdict</div><div className="font-semibold">{crit.verdict} · score {crit.score}</div></div>
        <div className="rounded-lg bg-muted px-3 py-2"><div className="text-xs text-muted-foreground">Remaining gaps</div><div>{crit.coverage_gaps?.join(", ") || "none"}</div></div>
        <div className="rounded-lg bg-muted px-3 py-2"><div className="text-xs text-muted-foreground">Critic notes</div><div className="text-xs">{crit.feedback}</div></div>
      </div>
      {a.payload.jira_comment_note && <div className="text-xs text-muted-foreground">{a.payload.jira_comment_note}</div>}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <TypeFilterBar cases={cases} value={type} onChange={setType} />
        {cases.length > 0 && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant={allApproved ? "default" : "outline"} disabled={busy || !visible.length} onClick={() => setAll("approve")}>
              {type === "all" ? `Accept all (${cases.length})` : `Accept shown (${visible.length})`}
            </Button>
            <Button size="sm" variant="danger" className={allRejected ? "bg-rose-soft" : undefined} disabled={busy || !visible.length} onClick={() => setAll("reject")}>
              {type === "all" ? `Reject all (${cases.length})` : `Reject shown (${visible.length})`}
            </Button>
          </div>
        )}
      </div>
      <div className="divide-y divide-border border border-border rounded-lg">
        {visible.map((c) => {
          const d = dec[c.case_key]?.decision || "pending";
          return (
            <div key={c.case_key} className={`px-3 py-2.5 ${d === "approve" ? "bg-teal-soft/30" : d === "reject" ? "bg-rose-soft/40" : d === "edit" ? "bg-primary-soft/40" : ""}`}>
              <div className="flex items-start gap-3">
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-[11px] text-muted-foreground">{c.case_key}</span>
                    <Badge variant={c.priority === "P1" ? "rose" : "gray"}>{c.priority}</Badge>
                    <Badge variant={isNonFunctional(c) ? "teal" : "indigo"}>{c.technique.replace("_", " ")}</Badge>
                    {c.covers?.map((x: string) => <Badge key={x}>{x}</Badge>)}
                    {c.confidence != null && <span className="text-[11px] text-muted-foreground">conf {Math.round(c.confidence * 100)}%</span>}
                    {c.review_note && <Badge variant="amber">{c.review_note}</Badge>}
                  </div>
                  <div className="font-medium text-heading mt-1">{c.title}</div>
                  <div className="text-xs text-muted-foreground mt-0.5">Expected: {c.expected}</div>
                  <div className="text-[11px] text-muted-foreground mt-0.5">Sources: {c.sources?.join(" · ")}{c.data_ref ? ` · data ${c.data_ref}` : ""}</div>
                  {c.code_refs?.length > 0 && (
                    <div className="mt-0.5 flex flex-wrap gap-1 text-[11px] text-muted-foreground">Code:
                      {c.code_refs.map((r: any) => <code key={`${r.path}:${r.start_line}`} className="rounded bg-muted px-1">{r.path}:{r.start_line}{r.end_line > r.start_line ? `-${r.end_line}` : ""}{r.symbol ? ` ${r.symbol}` : ""}</code>)}
                    </div>
                  )}
                  {c.assumptions?.length > 0 && <div className="text-[11px] text-amber mt-0.5">Assumption: {c.assumptions.join("; ")}</div>}
                  {editing === c.case_key && (
                    <div className="mt-2 space-y-2">
                      <Input className="w-full border border-border rounded px-2 py-1" defaultValue={c.title}
                        onChange={(e) => set(c.case_key, { decision: "edit", edits: { ...(dec[c.case_key]?.edits || {}), title: e.target.value } })} />
                      <Textarea className="w-full border border-border rounded px-2 py-1 text-xs" rows={3} defaultValue={c.steps.join("\n")}
                        onChange={(e) => set(c.case_key, { decision: "edit", edits: { ...(dec[c.case_key]?.edits || {}), steps: e.target.value.split("\n").filter(Boolean) } })} />
                      <Textarea className="w-full border border-border rounded px-2 py-1" rows={2} defaultValue={c.expected}
                        onChange={(e) => set(c.case_key, { decision: "edit", edits: { ...(dec[c.case_key]?.edits || {}), expected: e.target.value } })} />
                    </div>
                  )}
                  {d === "reject" && (
                    <Input className="mt-2 w-full border border-border rounded px-2 py-1 text-xs" placeholder="Reason (teaches QAForge)…"
                      value={dec[c.case_key]?.reason || ""} onChange={(e) => set(c.case_key, { reason: e.target.value })} />
                  )}
                </div>
                <div className="flex gap-1 shrink-0">
                  <Button size="sm" variant={d === "approve" ? "default" : "outline"} onClick={() => { set(c.case_key, { decision: "approve" }); setEditing(null); }}>Approve</Button>
                  <Button size="sm" variant={d === "edit" ? "default" : "outline"} onClick={() => { set(c.case_key, { decision: "edit" }); setEditing(c.case_key); }}>Edit</Button>
                  <Button size="sm" variant="danger" onClick={() => { set(c.case_key, { decision: "reject" }); setEditing(null); }}>Reject</Button>
                </div>
              </div>
            </div>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Input className="flex-1 min-w-[260px] border border-border rounded-lg px-3 py-1.5" placeholder="Ask for more cases, e.g. empty input, expired session (comma-separated)"
          value={more} onChange={(e) => setMore(e.target.value)} />
      </div>
      <div className="flex items-center gap-3">
        {more.trim() ? (
          <Button disabled={busy} onClick={() => decide({ status: "approved", more: more.split(",").map((x) => x.trim()).filter(Boolean) })}>Send back for more cases</Button>
        ) : (
          <Button variant={rejectOnly ? "danger" : "default"} disabled={busy || !Object.keys(dec).length} onClick={() => decide({ status: "approved", decisions: Object.entries(dec).map(([case_key, v]) => ({ case_key, ...v })) })}>
            {rejectOnly
              ? `Reject (${counts.reject || 0} rejected, ${counts.pending || 0} left pending)`
              : `Add to test library (${approvedCount} approved, ${counts.reject || 0} rejected, ${counts.pending || 0} left pending)`}
          </Button>
        )}
        <span className="text-xs text-muted-foreground">Only the cases you approve enter the library. You can automate them afterwards.</span>
      </div>
    </div>
  );
}

function Automation({ a, busy, decide }: GP) {
  const validations = a.payload.validations || [];
  const blocksRun = (run: any) => run?.status === "failed" && run?.blocking !== false;
  const blocked = !validations.length || validations.some((check: any) => !check.ok || blocksRun(check.run));
  const batches = a.payload.batches || 1;
  const contract = validations[0]?.contract;
  const repairs = validations.reduce((n: number, v: any) => n + (v.repairs || 0), 0);
  const left: any[] = a.payload.not_automated || [];
  const SORT: Record<string, [string, any]> = {
    test_mistake: ["Test mistake", "rose"], possible_bug: ["Possible product bug", "amber"], needs_app: ["Needs the running app: runs in CI", "gray"],
  };
  return (
    <div className="space-y-3 text-sm">
      {contract && (
        <p className="rounded-lg bg-muted px-3 py-2 text-xs text-muted-foreground">
          <b className="text-heading">Generated from the project&apos;s test contract:</b>{" "}
          {contract.fixtures?.length ? `fixtures ${contract.fixtures.join(", ")}` : "no fixtures found"}
          {contract.helpers?.length ? `; helpers ${contract.helpers.join(", ")}` : ""}
          {contract.routes ? `; ${contract.routes} API routes` : ""}
          {contract.test_users?.length ? `; test users ${contract.test_users.join(", ")}` : ""}
          {contract.profile_confirmed ? "; confirmed application profile" : "; no confirmed application profile yet"}
          {batches > 1 && <> · <b className="text-heading">{batches} batches</b></>}
          {repairs > 0 && <> · <b className="text-heading">{repairs} automatic repair round{repairs > 1 ? "s" : ""}</b></>}
        </p>
      )}
      {left.length > 0 && (
        <div className="text-xs">
          <b className="text-heading">Not automated with this test type</b>
          <ul className="list-disc pl-5 text-muted-foreground">{left.map((x) => <li key={x.case_id}>{x.case_id} {x.title}: {x.reason}</li>)}</ul>
        </div>
      )}
      {a.payload.files.map((f: any, i: number) => {
        const run = validations[i]?.run || {};
        const tests: any[] = run.tests || [];
        return (
        <div key={f.path} className="space-y-2">
          <div className="flex flex-wrap items-center gap-2"><code className="text-xs">{f.path}</code>
            {validations[i]?.batch && batches > 1 && <Badge variant="gray">batch {validations[i].batch}</Badge>}
            <Badge variant={validations[i]?.ok ? "teal" : "rose"}>{validations[i]?.ok ? "static checks passed" : "issues"}</Badge>
          </div>
          <div className="rounded-lg border px-3 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <b className="text-heading">Run before review:</b>
              <Badge variant={run.status === "passed" ? "teal" : run.status === "failed" ? (blocksRun(run) ? "rose" : "amber") : "gray"}>{run.status || "not run"}</Badge>
              <span className="text-xs text-muted-foreground">{run.detail || "No isolated run was recorded."}</span>
            </div>
            {tests.length > 0 && (
              <ul className="mt-2 space-y-1 text-xs">
                {tests.map((t: any) => (
                  <li key={t.name}>
                    <Badge variant={t.status === "passed" ? "teal" : SORT[t.sorted]?.[1] || "rose"}>{t.status === "passed" ? "passed" : SORT[t.sorted]?.[0] || t.status}</Badge>{" "}
                    <code className="break-all">{t.name.split("::").pop()}</code>
                    {t.status !== "passed" && (t.why || t.message) && <span className="block pl-1 text-muted-foreground">{t.why || t.message}</span>}
                  </li>
                ))}
              </ul>
            )}
            {run.status === "failed" && !blocksRun(run) && <p className="mt-2 text-xs text-amber">Every failure is a possible product bug or needs the running app. Check them before approving: a test that catches a real bug should be kept.</p>}
          </div>
          {validations[i]?.issues?.length > 0 && <div className="text-rose text-xs">{validations[i].issues.join("; ")}</div>}
          <DiffView diff={f.content} path={f.path} />
        </div>
        );
      })}
      <div className="flex gap-2 qf-decide">
        <Button disabled={busy || blocked} onClick={() => decide({ status: "approved" })}>Create branch + patch</Button>
        <Button variant="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject</Button>
      </div>
    </div>
  );
}

function Bug({ a, busy, decide }: GP) {
  const b = a.payload.bug;
  const [title, setTitle] = useState(b.title);
  const [sev, setSev] = useState(b.severity);
  return (
    <div className="space-y-3 text-sm">
      <div className="text-muted-foreground">Triage: <b className="text-heading">{a.payload.triage.category}</b> ({Math.round(a.payload.triage.confidence * 100)}%) — {a.payload.triage.explanation}</div>
      {b.duplicate_reason && <div className="rounded-lg bg-amber-soft px-3 py-2 text-amber">{b.duplicate_reason}</div>}
      <div className="grid md:grid-cols-4 gap-2">
        <Input className="md:col-span-3 border border-border rounded-lg px-3 py-1.5" value={title} onChange={(e) => setTitle(e.target.value)} />
        <NativeSelect className="border border-border rounded-lg px-2" value={sev} onChange={(e) => setSev(e.target.value)}>
          {["P1", "P2", "P3", "P4"].map((p) => <option key={p}>{p}</option>)}
        </NativeSelect>
      </div>
      <div><b>Summary:</b> {b.summary}</div>
      <ol className="list-decimal pl-5">{b.steps_to_reproduce.map((s: string) => <li key={s}>{s}</li>)}</ol>
      <div><b>Expected:</b> {b.expected}</div><div><b>Actual:</b> {b.actual}</div>
      <div className="text-xs text-muted-foreground">Evidence: {b.evidence.join(" · ")} · Suspected area: {b.suspected_area}</div>
      <div className="flex gap-2">
        <Button disabled={busy} onClick={() => decide({ status: "approved", edits: { title, severity: sev } })}>File in Jira</Button>
        <Button variant="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject draft</Button>
      </div>
    </div>
  );
}

function Heal({ a, busy, decide }: GP) {
  const p = a.payload.proposal;
  return (
    <div className="space-y-3 text-sm">
      <div>Replace <code className="bg-rose-soft text-rose px-1 rounded">{p.old_locator}</code> with <code className="bg-teal-soft text-teal px-1 rounded">{p.new_locator}</code>
        <span className="text-muted-foreground"> ({p.strategy}, confidence {Math.round(p.confidence * 100)}%)</span></div>
      <div className="text-muted-foreground">{p.rationale}</div>
      <div className="text-xs">File: <code>{a.payload.patch.path}</code> · checks: {a.payload.patch.checks.ok ? "passed" : a.payload.patch.checks.issues.join("; ")}</div>
      <DiffView diff={a.payload.patch.diff || a.payload.patch.content} path={a.payload.patch.path} />
      <div className="flex gap-2 qf-decide">
        <Button disabled={busy} onClick={() => decide({ status: "approved" })}>Create fix branch</Button>
        <Button variant="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject</Button>
      </div>
    </div>
  );
}

function Quarantine({ a, busy, decide }: GP) {
  const p = a.payload;
  return (
    <div className="space-y-3 text-sm">
      <div><b className="text-heading">{p.test}</b> passes and fails without a code change (flakiness {p.flakiness}).</div>
      {p.triage?.explanation && <div className="text-muted-foreground">{p.triage.explanation}</div>}
      <div className="grid grid-cols-[110px_1fr] gap-y-1">
        <span className="text-muted-foreground">File</span><code className="text-xs">{p.file}</code>
        <span className="text-muted-foreground">Branch</span><code className="text-xs">{p.branch}</code>
      </div>
      <div className="rounded-lg bg-amber-soft px-3 py-2 text-amber">{p.change}</div>
      <div className="flex gap-2 qf-decide">
        <Button disabled={busy} onClick={() => decide({ status: "approved", approve: true })}>Approve</Button>
        <Button variant="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject</Button>
      </div>
    </div>
  );
}

function AnalysisComment({ a, busy, decide }: GP) {
  return (
    <div className="space-y-3 text-sm">
      <div className="text-muted-foreground">This comment will be posted on {a.payload.story_key} in Jira only if you approve it.</div>
      <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-muted p-3 font-mono text-xs">{a.payload.comment}</pre>
      <div className="flex gap-2 qf-decide">
        <Button disabled={busy} onClick={() => decide({ status: "approved", approve: true })}>Post to Jira</Button>
        <Button variant="outline" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Don’t post</Button>
      </div>
    </div>
  );
}

function PublishPr({ a, busy, decide }: GP) {
  const p = a.payload;
  const [title, setTitle] = useState<string>(p.title);
  const [body, setBody] = useState<string>(p.body);
  return (
    <div className="space-y-3 text-sm">
      <div className="rounded-lg bg-amber-soft/60 px-3 py-2 text-amber text-xs">
        This pushes the branch to GitHub{p.repo ? <> (<code>{p.repo}</code>)</> : null} and opens a pull request. Nothing is merged or deployed by QAForge.
        A second person must approve; you cannot approve a run you started.
      </div>
      <div className="grid grid-cols-[110px_1fr] gap-y-1">
        <span className="text-muted-foreground">Branch</span><code className="text-xs">{p.branch}</code>
        <span className="text-muted-foreground">Into</span><code className="text-xs">{p.base}</code>
      </div>
      <label className="block">PR title
        <Input className="mt-1 w-full rounded border border-border px-2 py-1" value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="block">PR description
        <Textarea className="mt-1 w-full rounded border border-border px-2 py-1 font-mono text-xs" rows={7} value={body} onChange={(e) => setBody(e.target.value)} />
      </label>
      <div>
        <div className="text-muted-foreground mb-1">Files ({p.files.length})</div>
        <ul className="list-disc pl-5">{p.files.map((f: string) => <li key={f}><code className="text-xs">{f}</code></li>)}</ul>
      </div>
      <div className="flex gap-2 qf-decide">
        <Button disabled={busy || !title.trim()} onClick={() => decide({ status: "approved", title, body })}>Push branch + open PR</Button>
        <Button variant="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject</Button>
      </div>
    </div>
  );
}

function LowConfidence({ a, busy, decide }: GP) {
  const [cat, setCat] = useState(a.payload.triage.category);
  return (
    <div className="space-y-3 text-sm">
      <div>QAForge is only {Math.round(a.payload.triage.confidence * 100)}% sure why this failed: {a.payload.triage.explanation}</div>
      <Json data={a.payload.evidence} max={200} />
      <div className="flex gap-2 items-center">
        <NativeSelect className="border border-border rounded-lg px-2 py-1.5" value={cat} onChange={(e) => setCat(e.target.value)}>
          {["product_bug", "flaky", "script_locator", "environment", "test_data"].map((c) => <option key={c}>{c}</option>)}
        </NativeSelect>
        <Button disabled={busy} onClick={() => decide({ status: "approved", category: cat })}>Confirm category</Button>
      </div>
    </div>
  );
}

/** Shown instead of the approve buttons when your role may not decide this gate. */
function RequestBar({ a, onSent }: { a: any; onSent: () => void }) {
  const { toast } = useToast();
  const { me } = useAuth();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const mine = a.request && a.request.by === me?.username;
  const send_ = async () => {
    setBusy(true);
    try { await send(`/api/approvals/${a.id}/request-approval`, { note }); toast("Request sent. A lead will see it in the Review queue.", "success"); onSent(); }
    catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };
  return (
    <div className="mb-4 rounded-xl border border-primary/30 bg-primary-soft p-4 text-sm">
      <div className="font-medium text-heading">You can review this, but only a lead or admin can approve it.</div>
      <p className="text-muted-foreground mt-1">{a.cannot_decide_reason}. This step {a.gate === "heal" ? "creates a fix branch" : a.gate === "quarantine" ? "commits to the repository" : a.gate === "publish_pr" ? "pushes to GitHub and opens a pull request" : "creates a branch with code"}, so nothing happens until someone with the right role approves.</p>
      {a.request ? (
        <div className="mt-3 text-heading">✓ {mine ? "You asked" : `${a.request.by} asked`} for approval{a.request.note ? <>: “{a.request.note}”</> : ""}. Waiting for a lead.</div>
      ) : (
        <div className="mt-3 flex flex-col sm:flex-row gap-2">
          <Input className="flex-1 rounded-lg border border-border bg-card px-3 py-2 text-sm" placeholder="Optional note for the lead" value={note} onChange={(e) => setNote(e.target.value)} />
          <Button disabled={busy} onClick={send_}>{busy ? "Sending…" : "Send approval request to lead"}</Button>
        </div>
      )}
    </div>
  );
}
