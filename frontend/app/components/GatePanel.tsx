"use client";
import { APPROVAL, WHY_FAILED } from "../lib/words";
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
import { Checkbox } from "@/components/ui/checkbox";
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
      toast(body.status === "rejected" || body.approve === false ? "Rejected. Nothing will be changed." : "Approved.", "success");
      onDone();
    } catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };

  const readOnly = a.can_decide === false && a.status === "pending";
  const title = <span className="flex flex-wrap items-center gap-2"><Badge variant="amber">{APPROVAL[a.gate] || "Approval"}</Badge><span className="min-w-0 wrap-anywhere">{a.title}</span></span>;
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
      {a.gate === "publish_pr" && <PublishPr a={a} busy={busy} decide={decide} />}
      {a.gate === "low_confidence" && <LowConfidence a={a} busy={busy} decide={decide} />}
      {a.gate === "quarantine" && <Quarantine a={a} busy={busy} decide={decide} />}
      </fieldset>
    </CardContent></Card>
  );
}

type GP = { a: any; busy: boolean; decide: (b: any) => void };

function Clarify({ a, busy, decide }: GP) {
  const p = a.payload;
  const [post, setPost] = useState(false);
  const [ans, setAns] = useState<Record<string, string>>({});
  const st = p.question_stats || {};
  const assumptions: any[] = p.assumptions || [];
  const open = assumptions.filter((x) => x.status === "open");
  const resolved = assumptions.filter((x) => x.status === "resolved");
  const answers = () => Object.entries(ans).filter(([, v]) => v.trim()).map(([id, answer]) => ({ id, answer }));
  const { toast } = useToast();
  const [asked, setAsked] = useState<any>(p.asked);
  const [reply, setReply] = useState<any>(null);
  const [checking, setChecking] = useState(false);
  const readReplies = async () => {
    setChecking(true);
    try {
      const r = await get(`/api/approvals/${a.id}/replies`);
      setReply(r);
      // fill empty boxes only: what the tester typed is never overwritten
      setAns((now) => ({ ...Object.fromEntries(Object.entries(r.answers).map(([id, x]: any) => [id, x.answer])), ...Object.fromEntries(Object.entries(now).filter(([, v]) => v.trim())) }));
    } catch (e: any) { toast(e.message, "error"); } finally { setChecking(false); }
  };
  const askPo = async () => {
    setChecking(true);
    try { setAsked(await send(`/api/approvals/${a.id}/ask-po`)); toast("Posted on the Jira story. These questions stay open.", "success"); }
    catch (e: any) { toast(e.message, "error"); } finally { setChecking(false); }
  };
  useEffect(() => { if (p.asked) readReplies(); }, [a.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const from = (id: string) => reply?.answers?.[id] && ans[id] === reply.answers[id].answer
    ? <div className="mt-1 text-xs text-amber">From {reply.answers[id].by} on Jira. Check it before you submit.</div> : null;
  return (
    <div className="space-y-4 text-sm">
      {p.injection_warnings?.length > 0 && (
        <div className="rounded-lg bg-rose-soft text-rose px-3 py-2">
          <b>Guardrail:</b> possible prompt injection in the ticket was detected and ignored.
          <ul className="list-disc pl-5 mt-1">{p.injection_warnings.map((w: string) => <li key={w}>{w}</li>)}</ul>
        </div>
      )}
      <div className="text-muted-foreground">
        Ambiguity score <b className="text-heading">{p.ambiguity_score}</b>.
        {st.raised != null && (
          <> QAForge considered <b className="text-heading">{st.raised}</b> questions and only needs you for <b className="text-heading">{st.asked}</b>:{" "}
            {st.from_context + st.from_decisions + st.from_knowledge_base} were answered from the project context, earlier decisions or documents
            {st.demoted ? `, ${st.demoted} assumed` : ""}.</>
        )}
      </div>
      {p.code_context && <div className="text-muted-foreground">{p.code_context}</div>}
      {p.mismatches?.length > 0 && (
        <div className="rounded-lg bg-amber-soft px-3 py-2">
          <div className="font-semibold text-amber mb-1">Story vs code mismatch</div>
          {p.mismatches.map((m: any, i: number) => (
            <div key={i}><b>{m.description}</b> — story: “{m.story_says}”, code: <code>{m.code_says}</code> ({m.code_ref})</div>
          ))}
        </div>
      )}
      {p.questions.length > 0 && (
        <div className="space-y-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Needs your answer</div>
          {p.questions.map((q: any) => (
            <div key={q.id}>
              <div className="font-medium text-heading">{q.id}. {q.question}</div>
              <div className="text-xs text-muted-foreground mb-1">{q.why}{q.assumed_answer ? ` · if unanswered we assume: ${q.assumed_answer}` : ""}</div>
              <Input className="w-full border border-border rounded-lg px-3 py-1.5" placeholder="PO answer…"
                value={ans[q.id] || ""} onChange={(e) => setAns({ ...ans, [q.id]: e.target.value })} />
              {from(q.id)}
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
              {from(x.id)}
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
      {asked && (
        <div className="space-y-2 rounded-lg bg-primary-soft px-3 py-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{asked.by} posted these questions on the Jira story.</span>
            <Button size="sm" variant="outline" disabled={checking} onClick={readReplies}>{checking ? "Reading…" : "Read replies from Jira"}</Button>
          </div>
          {reply && !Object.keys(reply.answers).length && !reply.other.length && <div className="text-muted-foreground">No reply yet.</div>}
          {reply?.other.map((c: any, i: number) => <div key={i} className="rounded bg-card px-2 py-1 text-[13px]"><b>{c.author}:</b> {c.body}</div>)}
        </div>
      )}
      {p.jira_comment && !asked && (
        <div className="rounded-lg border border-border px-3 py-2">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <Button size="sm" variant="outline" disabled={busy || checking} onClick={askPo}>Post to Jira and wait for a reply</Button>
            <span className="text-xs text-muted-foreground">The questions stay open until you submit them.</span>
          </div>
          <label className="flex items-center gap-2 font-medium text-heading">
            <Checkbox checked={post} onCheckedChange={(v) => setPost(v === true)} />Or post this comment when I submit
          </label>
          <pre className="mt-2 max-h-48 overflow-auto font-mono text-xs whitespace-pre-wrap text-muted-foreground">{p.jira_comment}</pre>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => decide({ status: "answered", answers: answers(), post_comment: post })}>Submit & continue</Button>
        <Button variant="outline" disabled={busy} onClick={() => decide({ status: "answered", proceed_with_assumptions: true, answers: answers(), post_comment: post })}>Skip unanswered — proceed with labelled assumptions</Button>
      </div>
    </div>
  );
}

function Review({ a, busy, decide }: GP) {
  const crit = a.payload.critique || {};
  const [dec, setDec] = useState<Record<string, any>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const [more, setMore] = useState("");
  const [post, setPost] = useState(false);
  const [type, setType] = useState<TypeFilter>("all");          // only changes what is shown; every case keeps its decision
  const set = (k: string, v: any) => setDec({ ...dec, [k]: { ...(dec[k] || {}), ...v } });
  const cases: any[] = a.cases || [];
  const counts = cases.reduce((acc, c) => { const d = dec[c.case_key]?.decision || "open"; acc[d] = (acc[d] || 0) + 1; return acc; }, {} as any);
  const accepted = (counts.approve || 0) + (counts.edit || 0);
  const decided = accepted + (counts.reject || 0);
  const shown = cases.filter((c) => matchesType(c, type));
  const approveShown = () => setDec((now) => ({ ...now, ...Object.fromEntries(shown.filter((c) => !now[c.case_key]?.decision).map((c) => [c.case_key, { decision: "approve" }])) }));

  return (
    <div className="space-y-4 text-sm">
      <div className="grid md:grid-cols-3 gap-3">
        <div className="rounded-lg bg-muted px-3 py-2"><div className="text-xs text-muted-foreground">Automatic check</div><div className="font-semibold">{crit.verdict === "pass" && !crit.coverage_gaps?.length ? "No problems found" : "Some gaps remain"}</div></div>
        <div className="rounded-lg bg-muted px-3 py-2"><div className="text-xs text-muted-foreground">Remaining gaps</div><div>{crit.coverage_gaps?.join(", ") || "none"}</div></div>
        <div className="rounded-lg bg-muted px-3 py-2"><div className="text-xs text-muted-foreground">Notes from the check</div><div className="text-xs">{crit.feedback}</div></div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <TypeFilterBar cases={cases} value={type} onChange={setType} />
        <Button size="sm" variant="outline" disabled={!shown.some((c) => !dec[c.case_key]?.decision)} onClick={approveShown}>Approve all shown</Button>
      </div>
      <div className="divide-y divide-border border border-border rounded-lg">
        {shown.map((c) => {
          const d = dec[c.case_key]?.decision || "";
          return (
            <div key={c.case_key} className={`px-3 py-2.5 ${d === "reject" ? "bg-rose-soft/40" : d === "edit" ? "bg-primary-soft/40" : ""}`}>
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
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
        <Input className="flex-1 min-w-[260px] border border-border rounded-lg px-3 py-1.5" placeholder="Ask for more cases, e.g. what happens when the network drops (comma-separated)"
          value={more} onChange={(e) => setMore(e.target.value)} />
      </div>
      {!more.trim() && (
        <label className="flex items-center gap-2">
          <Checkbox checked={post} onCheckedChange={(v) => setPost(v === true)} />
          Also comment on the Jira story: how many cases were added and which acceptance criteria they cover
        </label>
      )}
      <div className="flex flex-wrap items-center gap-3">
        {more.trim() ? (
          <Button disabled={busy} onClick={() => decide({ status: "approved", more: more.split(",").map((x) => x.trim()).filter(Boolean) })}>Send back for more cases</Button>
        ) : (
          <Button disabled={busy || !decided} onClick={() => decide({ status: "approved", post_comment: post, decisions: Object.entries(dec).map(([case_key, v]) => ({ case_key, ...v })) })}>
            Add to test library ({accepted} approved, {counts.reject || 0} rejected, {cases.length - decided} not decided)
          </Button>
        )}
        <span className="text-xs text-muted-foreground">Only the cases you approve enter the library. A case you do not decide on stays a draft.</span>
      </div>
    </div>
  );
}

function Automation({ a, busy, decide }: GP) {
  return (
    <div className="space-y-3 text-sm">
      {a.payload.run && (
        <div className={`rounded-lg px-3 py-2 ${a.payload.run.status === "passed" ? "bg-teal-soft text-teal" : a.payload.run.status === "failed" ? "bg-rose-soft text-rose" : "bg-amber-soft text-amber"}`}>
          <b>{a.payload.run.detail}</b>{a.payload.run.status === "not_run" && " CI runs them after the pull request is opened."}
          {a.payload.run.output && <details className="mt-1"><summary className="cursor-pointer text-xs">Output</summary><pre className="max-h-48 overflow-auto whitespace-pre-wrap text-[11px]">{a.payload.run.output}</pre></details>}
        </div>
      )}
      {a.payload.files.map((f: any, i: number) => (
        <div key={f.path}>
          <div className="flex items-center gap-2 mb-1"><code className="text-xs">{f.path}</code>
            <Badge variant={a.payload.validations[i]?.ok ? "teal" : "rose"}>{a.payload.validations[i]?.ok ? "static checks passed" : "issues"}</Badge>
          </div>
          {a.payload.validations[i]?.issues?.length > 0 && <div className="text-rose text-xs">{a.payload.validations[i].issues.join("; ")}</div>}
          <DiffView diff={f.content} path={f.path} />
        </div>
      ))}
      <div className="flex gap-2 qf-decide">
        <Button disabled={busy} onClick={() => decide({ status: "approved" })}>Create branch + patch</Button>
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
      <div className="text-muted-foreground">Why it failed: <b className="text-heading">{WHY_FAILED[a.payload.triage.category] || a.payload.triage.category}</b> ({Math.round(a.payload.triage.confidence * 100)}%) — {a.payload.triage.explanation}</div>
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

function Quarantine({ a, busy, decide }: GP) {
  const p = a.payload;
  return (
    <div className="space-y-3 text-sm">
      <div><code className="text-xs break-all">{p.test}</code> looks flaky (flakiness {p.flakiness}). Recent results: {p.history?.join(", ")}.</div>
      <div className="text-muted-foreground">{p.reason}</div>
      <div className="rounded-lg bg-amber-soft px-3 py-2 text-amber">
        Approving commits a change to <code className="text-xs">{p.file}</code> on branch <code className="text-xs">{p.branch}</code>
        {p.repo ? <> of <code className="text-xs break-all">{p.repo}</code></> : null}, so the test is skipped from the next run. To undo it, delete its entry from that file.
      </div>
      <div className="flex gap-2 qf-decide">
        <Button disabled={busy} onClick={() => decide({ status: "approved" })}>Quarantine the test</Button>
        <Button variant="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Keep it running</Button>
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
    try { await send(`/api/approvals/${a.id}/request-approval`, { note }); toast("Request sent. A lead will see it in My work.", "success"); onSent(); }
    catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };
  return (
    <div className="mb-4 rounded-xl border border-primary/30 bg-primary-soft p-4 text-sm">
      <div className="font-medium text-heading">You can review this, but only a lead or admin can approve it.</div>
      <p className="text-muted-foreground mt-1">{a.cannot_decide_reason}. This step {a.gate === "heal" ? "creates a fix branch" : a.gate === "publish_pr" ? "pushes to GitHub and opens a pull request" : a.gate === "quarantine" ? "commits to the repository" : "creates a branch with code"}, so nothing happens until someone with the right role approves.</p>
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
