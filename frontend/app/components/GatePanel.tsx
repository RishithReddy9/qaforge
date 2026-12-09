"use client";
import { useEffect, useState } from "react";
import { currentUser, get, send } from "../lib/api";
import { useToast } from "../lib/toast";
import DiffView from "./DiffView";
import { Badge, Btn, Card, Json } from "./ui";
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
      toast(body.status === "rejected" || body.approve === false ? "Rejected. The agent will not act on it." : "Approved. The run continues.", "success");
      onDone();
    } catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };

  const readOnly = a.can_decide === false && a.status === "pending";
  const title = <span className="flex items-center gap-2"><Badge tone="amber">Human gate · {a.gate}</Badge>{a.title}</span>;
  return (
    <Card className="border-amber/50 ring-2 ring-amber/20 mb-5" title={title}>
      {a.request && !readOnly && (
        <div className="mb-3 rounded-lg bg-indigo-soft text-indigo text-sm px-3 py-2">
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
      </fieldset>
    </Card>
  );
}

type GP = { a: any; busy: boolean; decide: (b: any) => void };

function Clarify({ a, busy, decide }: GP) {
  const p = a.payload;
  const [ans, setAns] = useState<Record<string, string>>({});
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
      <div className="text-muted">
        Ambiguity score <b className="text-navy">{p.ambiguity_score}</b>.
        {st.raised != null && (
          <> QAForge considered <b className="text-navy">{st.raised}</b> questions and only needs you for <b className="text-navy">{st.asked}</b>:{" "}
            {st.from_context + st.from_decisions + st.from_knowledge_base} were answered from the project context, earlier decisions or documents
            {st.demoted ? `, ${st.demoted} assumed` : ""}. Also posted on the Jira story.</>
        )}
      </div>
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
          <div className="text-xs font-semibold uppercase tracking-wide text-muted">Needs your answer</div>
          {p.questions.map((q: any) => (
            <div key={q.id}>
              <div className="font-medium text-navy">{q.id}. {q.question}</div>
              <div className="text-xs text-muted mb-1">{q.why}{q.assumed_answer ? ` · if unanswered we assume: ${q.assumed_answer}` : ""}</div>
              <input className="w-full border border-line rounded-lg px-3 py-1.5" placeholder="PO answer…"
                value={ans[q.id] || ""} onChange={(e) => setAns({ ...ans, [q.id]: e.target.value })} />
            </div>
          ))}
        </div>
      )}
      {open.length > 0 && (
        <div className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wide text-muted">Assumed — tests will use these unless you correct them (optional)</div>
          {open.map((x: any) => (
            <div key={x.id} className="rounded-lg bg-canvas px-3 py-2">
              <div className="text-xs text-muted">{x.id} · {x.question}</div>
              <div className="text-[13px] mb-1">{x.statement}</div>
              <input className="w-full border border-line rounded-lg px-3 py-1" placeholder="Correct this assumption (leave empty to accept)…"
                value={ans[x.id] || ""} onChange={(e) => setAns({ ...ans, [x.id]: e.target.value })} />
            </div>
          ))}
        </div>
      )}
      {resolved.length > 0 && (
        <details className="rounded-lg border border-line px-3 py-2">
          <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-muted">
            Already answered by the project ({resolved.length}) — not asked
          </summary>
          <ul className="mt-2 space-y-1.5">
            {resolved.map((x: any) => (
              <li key={x.id} className="text-[13px]"><Badge tone="teal">{x.source}</Badge> <span className="text-muted">{x.question}</span><br />{x.statement}</li>
            ))}
          </ul>
        </details>
      )}
      <div className="flex gap-2">
        <Btn disabled={busy} onClick={() => decide({ status: "answered", answers: answers() })}>Submit & continue</Btn>
        <Btn kind="secondary" disabled={busy} onClick={() => decide({ status: "answered", proceed_with_assumptions: true, answers: answers() })}>Skip unanswered — proceed with labelled assumptions</Btn>
      </div>
    </div>
  );
}

function Review({ a, busy, decide }: GP) {
  const crit = a.payload.critique || {};
  const [dec, setDec] = useState<Record<string, any>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const [more, setMore] = useState("");
  const [automate, setAutomate] = useState(false);
  const set = (k: string, v: any) => setDec({ ...dec, [k]: { ...(dec[k] || {}), ...v } });
  const cases: any[] = a.cases || [];
  const counts = cases.reduce((acc, c) => { const d = dec[c.case_key]?.decision || "approve"; acc[d] = (acc[d] || 0) + 1; return acc; }, {} as any);

  return (
    <div className="space-y-4 text-sm">
      <div className="grid md:grid-cols-3 gap-3">
        <div className="rounded-lg bg-canvas px-3 py-2"><div className="text-xs text-muted">Critic verdict</div><div className="font-semibold">{crit.verdict} · score {crit.score}</div></div>
        <div className="rounded-lg bg-canvas px-3 py-2"><div className="text-xs text-muted">Remaining gaps</div><div>{crit.coverage_gaps?.join(", ") || "none"}</div></div>
        <div className="rounded-lg bg-canvas px-3 py-2"><div className="text-xs text-muted">Critic notes</div><div className="text-xs">{crit.feedback}</div></div>
      </div>
      <div className="divide-y divide-line border border-line rounded-lg">
        {cases.map((c) => {
          const d = dec[c.case_key]?.decision || "approve";
          return (
            <div key={c.case_key} className={`px-3 py-2.5 ${d === "reject" ? "bg-rose-soft/40" : d === "edit" ? "bg-indigo-soft/40" : ""}`}>
              <div className="flex items-start gap-3">
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-[11px] text-muted">{c.case_key}</span>
                    <Badge tone={c.priority === "P1" ? "rose" : "gray"}>{c.priority}</Badge>
                    <Badge tone="indigo">{c.technique.replace("_", " ")}</Badge>
                    {c.covers?.map((x: string) => <Badge key={x}>{x}</Badge>)}
                    {c.confidence != null && <span className="text-[11px] text-muted">conf {Math.round(c.confidence * 100)}%</span>}
                    {c.review_note && <Badge tone="amber">{c.review_note}</Badge>}
                  </div>
                  <div className="font-medium text-navy mt-1">{c.title}</div>
                  <div className="text-xs text-muted mt-0.5">Expected: {c.expected}</div>
                  <div className="text-[11px] text-muted mt-0.5">Sources: {c.sources?.join(" · ")}{c.data_ref ? ` · data ${c.data_ref}` : ""}</div>
                  {c.assumptions?.length > 0 && <div className="text-[11px] text-amber mt-0.5">Assumption: {c.assumptions.join("; ")}</div>}
                  {editing === c.case_key && (
                    <div className="mt-2 space-y-2">
                      <input className="w-full border border-line rounded px-2 py-1" defaultValue={c.title}
                        onChange={(e) => set(c.case_key, { decision: "edit", edits: { ...(dec[c.case_key]?.edits || {}), title: e.target.value } })} />
                      <textarea className="w-full border border-line rounded px-2 py-1 text-xs" rows={3} defaultValue={c.steps.join("\n")}
                        onChange={(e) => set(c.case_key, { decision: "edit", edits: { ...(dec[c.case_key]?.edits || {}), steps: e.target.value.split("\n").filter(Boolean) } })} />
                      <textarea className="w-full border border-line rounded px-2 py-1" rows={2} defaultValue={c.expected}
                        onChange={(e) => set(c.case_key, { decision: "edit", edits: { ...(dec[c.case_key]?.edits || {}), expected: e.target.value } })} />
                    </div>
                  )}
                  {d === "reject" && (
                    <input className="mt-2 w-full border border-line rounded px-2 py-1 text-xs" placeholder="Reason (teaches QAForge)…"
                      value={dec[c.case_key]?.reason || ""} onChange={(e) => set(c.case_key, { reason: e.target.value })} />
                  )}
                </div>
                <div className="flex gap-1 shrink-0">
                  <Btn small kind={d === "approve" ? "primary" : "secondary"} onClick={() => { set(c.case_key, { decision: "approve" }); setEditing(null); }}>Approve</Btn>
                  <Btn small kind={d === "edit" ? "primary" : "secondary"} onClick={() => { set(c.case_key, { decision: "edit" }); setEditing(c.case_key); }}>Edit</Btn>
                  <Btn small kind="danger" onClick={() => { set(c.case_key, { decision: "reject" }); setEditing(null); }}>Reject</Btn>
                </div>
              </div>
            </div>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <input className="flex-1 min-w-[260px] border border-line rounded-lg px-3 py-1.5" placeholder="Ask for more cases, e.g. partial refunds on EMI orders (comma-separated)"
          value={more} onChange={(e) => setMore(e.target.value)} />
        <label className="flex items-center gap-2 text-muted"><input type="checkbox" checked={automate} onChange={(e) => setAutomate(e.target.checked)} /> generate automation after publishing</label>
      </div>
      <div className="flex items-center gap-3">
        {more.trim() ? (
          <Btn disabled={busy} onClick={() => decide({ status: "approved", more: more.split(",").map((x) => x.trim()).filter(Boolean) })}>Send back for more cases</Btn>
        ) : (
          <Btn disabled={busy} onClick={() => decide({ status: "approved", automate, decisions: Object.entries(dec).map(([case_key, v]) => ({ case_key, ...v })) })}>
            Publish to TestRail ({(counts.approve || 0) + (counts.edit || 0)} approved, {counts.reject || 0} rejected)
          </Btn>
        )}
        <span className="text-xs text-muted">Approving authorises <code>testrail.add_cases</code> for this run only.</span>
      </div>
    </div>
  );
}

function Automation({ a, busy, decide }: GP) {
  return (
    <div className="space-y-3 text-sm">
      {a.payload.files.map((f: any, i: number) => (
        <div key={f.path}>
          <div className="flex items-center gap-2 mb-1"><code className="text-xs">{f.path}</code>
            <Badge tone={a.payload.validations[i]?.ok ? "teal" : "rose"}>{a.payload.validations[i]?.ok ? "sandbox checks passed" : "issues"}</Badge>
            {a.payload.validations[i]?.collected === true && <Badge tone="teal">pytest collected</Badge>}
          </div>
          {a.payload.validations[i]?.issues?.length > 0 && <div className="text-rose text-xs">{a.payload.validations[i].issues.join("; ")}</div>}
          <DiffView diff={f.content} path={f.path} />
        </div>
      ))}
      <div className="flex gap-2 qf-decide">
        <Btn disabled={busy} onClick={() => decide({ status: "approved" })}>Create branch + patch</Btn>
        <Btn kind="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject</Btn>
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
      <div className="text-muted">Triage: <b className="text-navy">{a.payload.triage.category}</b> ({Math.round(a.payload.triage.confidence * 100)}%) — {a.payload.triage.explanation}</div>
      {b.duplicate_reason && <div className="rounded-lg bg-amber-soft px-3 py-2 text-amber">{b.duplicate_reason}</div>}
      <div className="grid md:grid-cols-4 gap-2">
        <input className="md:col-span-3 border border-line rounded-lg px-3 py-1.5" value={title} onChange={(e) => setTitle(e.target.value)} />
        <select className="border border-line rounded-lg px-2" value={sev} onChange={(e) => setSev(e.target.value)}>
          {["P1", "P2", "P3", "P4"].map((p) => <option key={p}>{p}</option>)}
        </select>
      </div>
      <div><b>Summary:</b> {b.summary}</div>
      <ol className="list-decimal pl-5">{b.steps_to_reproduce.map((s: string) => <li key={s}>{s}</li>)}</ol>
      <div><b>Expected:</b> {b.expected}</div><div><b>Actual:</b> {b.actual}</div>
      <div className="text-xs text-muted">Evidence: {b.evidence.join(" · ")} · Suspected area: {b.suspected_area}</div>
      <div className="flex gap-2">
        <Btn disabled={busy} onClick={() => decide({ status: "approved", edits: { title, severity: sev } })}>File in Jira</Btn>
        <Btn kind="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject draft</Btn>
      </div>
    </div>
  );
}

function Heal({ a, busy, decide }: GP) {
  const p = a.payload.proposal;
  return (
    <div className="space-y-3 text-sm">
      <div>Replace <code className="bg-rose-soft text-rose px-1 rounded">{p.old_locator}</code> with <code className="bg-teal-soft text-teal px-1 rounded">{p.new_locator}</code>
        <span className="text-muted"> ({p.strategy}, confidence {Math.round(p.confidence * 100)}%)</span></div>
      <div className="text-muted">{p.rationale}</div>
      <div className="text-xs">File: <code>{a.payload.patch.path}</code> · checks: {a.payload.patch.checks.ok ? "passed" : a.payload.patch.checks.issues.join("; ")}</div>
      <DiffView diff={a.payload.patch.diff || a.payload.patch.content} path={a.payload.patch.path} />
      <div className="flex gap-2 qf-decide">
        <Btn disabled={busy} onClick={() => decide({ status: "approved" })}>Create fix branch</Btn>
        <Btn kind="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject</Btn>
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
        <span className="text-muted">Branch</span><code className="text-xs">{p.branch}</code>
        <span className="text-muted">Into</span><code className="text-xs">{p.base}</code>
      </div>
      <label className="block">PR title
        <input className="mt-1 w-full rounded border border-gray-300 px-2 py-1" value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="block">PR description
        <textarea className="mt-1 w-full rounded border border-gray-300 px-2 py-1 font-mono text-xs" rows={7} value={body} onChange={(e) => setBody(e.target.value)} />
      </label>
      <div>
        <div className="text-muted mb-1">Files ({p.files.length})</div>
        <ul className="list-disc pl-5">{p.files.map((f: string) => <li key={f}><code className="text-xs">{f}</code></li>)}</ul>
      </div>
      <div className="flex gap-2 qf-decide">
        <Btn disabled={busy || !title.trim()} onClick={() => decide({ status: "approved", title, body })}>Push branch + open PR</Btn>
        <Btn kind="danger" disabled={busy} onClick={() => decide({ status: "rejected", approve: false })}>Reject</Btn>
      </div>
    </div>
  );
}

function LowConfidence({ a, busy, decide }: GP) {
  const [cat, setCat] = useState(a.payload.triage.category);
  return (
    <div className="space-y-3 text-sm">
      <div>The triage agent is only {Math.round(a.payload.triage.confidence * 100)}% sure: {a.payload.triage.explanation}</div>
      <Json data={a.payload.evidence} max={200} />
      <div className="flex gap-2 items-center">
        <select className="border border-line rounded-lg px-2 py-1.5" value={cat} onChange={(e) => setCat(e.target.value)}>
          {["product_bug", "flaky", "script_locator", "environment", "test_data"].map((c) => <option key={c}>{c}</option>)}
        </select>
        <Btn disabled={busy} onClick={() => decide({ status: "approved", category: cat })}>Confirm category</Btn>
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
    <div className="mb-4 rounded-xl border border-indigo/30 bg-indigo-soft p-4 text-sm">
      <div className="font-medium text-navy">You can review this, but only a lead or admin can approve it.</div>
      <p className="text-muted mt-1">{a.cannot_decide_reason}. This step {a.gate === "heal" ? "creates a fix branch" : a.gate === "publish_pr" ? "pushes to GitHub and opens a pull request" : "creates a branch with code"}, so nothing happens until someone with the right role approves.</p>
      {a.request ? (
        <div className="mt-3 text-navy">✓ {mine ? "You asked" : `${a.request.by} asked`} for approval{a.request.note ? <>: “{a.request.note}”</> : ""}. Waiting for a lead.</div>
      ) : (
        <div className="mt-3 flex flex-col sm:flex-row gap-2">
          <input className="flex-1 rounded-lg border border-line bg-white px-3 py-2 text-sm" placeholder="Optional note for the lead" value={note} onChange={(e) => setNote(e.target.value)} />
          <Btn disabled={busy} onClick={send_}>{busy ? "Sending…" : "Send approval request to lead"}</Btn>
        </div>
      )}
    </div>
  );
}
