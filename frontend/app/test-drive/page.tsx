"use client";
import { useEffect, useState } from "react";
import { get, send } from "../lib/api";
import { Badge, Btn, Card, ErrorNote, PageHeader, Table } from "../components/ui";

export default function TestDrive() {
  const [cl, setCl] = useState<any>(null);
  const [pv, setPv] = useState<{ what: string; data: any } | null>(null);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => get("/api/test-drive").then(setCl).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const act = async (fn: () => Promise<any>) => { setErr(null); setBusy(true); try { await fn(); } catch (e: any) { setErr(String(e.message || e)); } setBusy(false); };
  const preview = (what: string) => act(async () => { setRes(null); setPv({ what, data: await get(`/api/test-drive/preview/${what}`) }); });
  const apply = (what: string) => act(async () => { setRes(await send(`/api/test-drive/apply/${what}`, { confirm: true })); setPv(null); await load(); });
  const ingest = () => act(async () => { await send("/api/test-drive/ingest"); await load(); });
  if (!cl) return <div><PageHeader title="Test drive" /><ErrorNote error={err} /></div>;
  const firstOpen = cl.steps.find((s: any) => !s.done)?.id;
  return (
    <div className="space-y-4">
      <PageHeader title="Test drive" kicker="Try QAForge end to end with sample Jira tickets and a sample app in your own GitHub repository">
        <a href="/connections" className="text-sm underline">← Connections</a>
      </PageHeader>
      <ErrorNote error={err} />
      <Card title="Your checklist">
        <ol className="space-y-3">
          {cl.steps.map((s: any, i: number) => (
            <li key={s.id} className="flex items-start gap-3">
              <span className={"mt-0.5 inline-flex h-6 w-6 items-center justify-center rounded-full text-xs " + (s.done ? "bg-green-600 text-white" : s.id === firstOpen ? "bg-blue-600 text-white" : "bg-gray-200")}>{s.done ? "✓" : i + 1}</span>
              <div className="flex-1">
                <div className="font-medium">{s.title} {s.id === firstOpen && <Badge tone="blue">next</Badge>}</div>
                <div className="text-sm text-gray-600">{s.help}</div>
                <div className="mt-1 flex gap-2">
                  {s.where && !s.done && <a className="text-sm underline" href={s.where}>Open Connections</a>}
                  {(s.id === "tickets" || s.id === "code") && <Btn small kind="secondary" disabled={busy} onClick={() => preview(s.id === "tickets" ? "jira" : "github")}>{s.done ? "Preview again" : "Preview"}</Btn>}
                  {s.id === "code" && s.done && <Btn small kind="secondary" disabled={busy} onClick={() => act(async () => { await send("/api/test-drive/apply/ci", { confirm: true }); })}>Run CI again</Btn>}
                  {s.id === "ingest" && <Btn small disabled={busy} onClick={ingest}>Load now</Btn>}
                  {s.id === "generate" && <a className="text-sm underline" href="/stories">Open stories</a>}
                  {s.id === "triage" && <a className="text-sm underline" href="/triage">Open triage</a>}
                </div>
              </div>
            </li>))}
        </ol>
      </Card>

      {pv && (
        <Card title={`Preview: ${pv.what === "jira" ? "Jira tickets" : "code push"}`}>
          <p className="text-sm">Target: <b>{pv.data.target}</b>. {pv.data.note}</p>
          <Table head={pv.what === "jira" ? ["Type", "Summary", "Action", "Detail"] : ["File", "Action", "Bytes"]}>
            {pv.data.items.map((i: any, n: number) => pv.what === "jira"
              ? <tr key={n}><td className="p-2">{i.kind}</td><td className="p-2">{i.summary}</td><td className="p-2">{i.action}{i.key ? ` (${i.key})` : ""}</td><td className="p-2">{i.detail}</td></tr>
              : <tr key={n}><td className="p-2 font-mono text-xs">{i.path}</td><td className="p-2">{i.action}</td><td className="p-2">{i.bytes}</td></tr>)}
          </Table>
          <div className="mt-3 flex gap-2">
            <Btn disabled={busy} onClick={() => apply(pv.what)}>Yes, do it</Btn>
            <Btn kind="secondary" onClick={() => setPv(null)}>Cancel</Btn>
          </div>
        </Card>)}

      {res && (
        <Card title="Done">
          {res.issues ? <ul className="text-sm">{res.issues.map((i: any) => <li key={i.key}>{i.status}: <a className="underline" href={i.url} target="_blank">{i.key}</a> {i.summary}</li>)}</ul>
            : <p className="text-sm">{res.commit ? `Pushed commit ${res.commit} (${res.files_changed} files). The workflow starts by itself; wait about 2 minutes, then load CI into QAForge.` : "Nothing changed; CI was started again."}</p>}
        </Card>)}

      <Card title="What QAForge should find">
        <ul className="list-disc pl-5 text-sm text-gray-700">
          <li>The refund story has a vague criterion (AC-5) and a hidden prompt-injection comment; the clarifier and the injection guard should react.</li>
          <li>The CI run has a rounding failure, a fragile-locator failure and a flaky pagination test; triage should separate product bug, test bug and flaky.</li>
          <li>The chatbot story is routed to AI app testing (hallucination, PII and jailbreak checks).</li>
        </ul>
      </Card>
    </div>
  );
}
