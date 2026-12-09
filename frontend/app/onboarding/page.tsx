"use client";
import { useEffect, useState } from "react";
import { fmtDate, get, send } from "../lib/api";
import { Badge, Btn, Card, Empty, ErrorNote, PageHeader, Table } from "../components/ui";

export default function Onboarding() {
  const [apps, setApps] = useState<any[]>([]);
  const [roots, setRoots] = useState<string[]>([]);
  const [cur, setCur] = useState<any>(null);          // profile row being viewed/edited
  const [drift, setDrift] = useState<any>(null);
  const [checks, setChecks] = useState<any[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ app_key: "", path: "", name: "", base_url: "" });
  const [note, setNote] = useState("");

  const load = () => get("/api/onboarding/apps").then(setApps).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); get("/api/onboarding/roots").then((r) => setRoots(r.allowed_roots)).catch(() => {}); }, []);
  const act = async (fn: () => Promise<any>) => { setErr(null); setBusy(true); try { await fn(); } catch (e: any) { setErr(String(e.message || e)); } setBusy(false); };
  const open = (id: string) => act(async () => { setCur(await get(`/api/onboarding/profiles/${id}`)); setChecks(null); setDrift(null); });
  const p = cur?.profile;
  const editable = cur?.status === "draft";
  const set = (path: string[], v: any) => {
    const next = JSON.parse(JSON.stringify(p));
    let o = next; path.slice(0, -1).forEach((k) => (o = o[k])); o[path[path.length - 1]] = v;
    setCur({ ...cur, profile: next });
  };
  const save = () => act(async () => setCur(await send(`/api/onboarding/profiles/${cur.id}`, { profile: cur.profile }, "PUT")));
  const confirm = () => act(async () => { await save(); setCur(await send(`/api/onboarding/profiles/${cur.id}/confirm`, { note })); await load(); });

  const Field = ({ label, path, mono = false }: { label: string; path: string[]; mono?: boolean }) => {
    const v = path.reduce((o: any, k) => o?.[k], p) ?? "";
    return (<label className="block text-xs text-muted">{label}
      <input disabled={!editable} className={`mt-0.5 w-full border border-line rounded px-2 py-1.5 text-sm text-navy disabled:bg-canvas ${mono ? "font-mono" : ""}`} value={v} onChange={(e) => set(path, e.target.value)} /></label>);
  };

  return (
    <div className="space-y-5">
      <PageHeader title="Application onboarding" kicker="Done once per application: QAForge drafts the profile from the code, a person confirms it, every agent then uses it" />
      <ErrorNote error={err} />
      <div className="grid grid-cols-3 gap-5">
        <div className="space-y-5">
          <Card title="Applications">
            {!apps.length ? <Empty>No application onboarded yet.</Empty> : (
              <div className="space-y-1">{apps.map((a) => (
                <div key={a.app_key} className="border border-line rounded-lg px-3 py-2 text-sm">
                  <div className="flex items-center gap-2"><span className="font-medium flex-1">{a.app_key}</span>
                    <Badge tone={a.state === "confirmed" ? "teal" : "amber"}>{a.state === "confirmed" ? `confirmed v${a.active_version}` : "draft"}</Badge></div>
                  <div className="text-[11px] text-muted">{a.confirmed_by ? `confirmed by ${a.confirmed_by} · ${fmtDate(a.confirmed_at)}` : "not confirmed yet"}</div>
                  <div className="flex gap-1.5 mt-1.5">
                    {a.draft_id && <Btn small kind="secondary" onClick={() => open(a.draft_id)}>Open draft v{a.draft_version}</Btn>}
                    {a.active_id && <Btn small kind="ghost" onClick={() => open(a.active_id)}>View confirmed</Btn>}
                    {a.active_id && !a.draft_id && <Btn small kind="ghost" onClick={() => act(async () => { const d = await send(`/api/onboarding/apps/${a.app_key}/revise`); await load(); setCur(d); })}>Revise</Btn>}
                    {a.active_id && <Btn small kind="ghost" onClick={() => act(async () => setDrift(await get(`/api/onboarding/apps/${a.app_key}/drift`)))}>Check drift</Btn>}
                  </div>
                </div>))}
              </div>
            )}
            {drift && (<div className="mt-3 text-sm"><Badge tone={drift.drifted ? "amber" : "teal"}>{drift.drifted ? "code has changed since onboarding" : "no drift"}</Badge>
              <ul className="mt-1 text-xs text-muted list-disc pl-4">{drift.changes.map((c: string) => <li key={c}>{c}</li>)}</ul></div>)}
          </Card>
          <Card title="Onboard a new application">
            <div className="space-y-2 text-sm">
              <input className="w-full border border-line rounded px-2 py-1.5" placeholder="Short key, e.g. PAY" value={form.app_key} onChange={(e) => setForm({ ...form, app_key: e.target.value })} />
              <input className="w-full border border-line rounded px-2 py-1.5" placeholder="Name (optional)" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              <input className="w-full border border-line rounded px-2 py-1.5 font-mono text-xs" placeholder="Folder with the source code" value={form.path} onChange={(e) => setForm({ ...form, path: e.target.value })} />
              <input className="w-full border border-line rounded px-2 py-1.5" placeholder="Base URL of the running app (optional)" value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} />
              <Btn disabled={busy || !form.app_key || !form.path} onClick={() => act(async () => { const d = await send("/api/onboarding/apps/draft", form); await load(); setCur(d); })}>Scan and draft profile</Btn>
              <div className="text-[11px] text-muted">QAForge reads file names, manifests and route declarations only. It never reads .env files, keys or certificates. Allowed folders: {roots.join(", ") || "…"}</div>
            </div>
          </Card>
        </div>

        <div className="col-span-2">
          {!cur ? <Card><Empty>Open a draft or onboard an application.</Empty></Card> : (
            <Card title={`${cur.app_key}: version ${cur.version} (${cur.status})`} actions={editable && <div className="flex gap-2">
              <Btn kind="secondary" onClick={save} disabled={busy}>Save</Btn>
              <Btn kind="secondary" onClick={() => act(async () => setChecks(await send(`/api/onboarding/profiles/${cur.id}/verify`, { check_url: true })))}>Verify</Btn></div>}>
              {cur.gaps.length > 0 && editable && <div className="text-sm text-amber mb-3">Still needed before you can confirm: {cur.gaps.join("; ")}</div>}
              <div className="grid grid-cols-2 gap-3">
                {Field({ label: "Name", path: ["name"] })}{Field({ label: "Source folder", path: ["repo", "local_path"], mono: true })}
                {Field({ label: "Repository URL", path: ["repo", "url"], mono: true })}{Field({ label: "Default branch", path: ["repo", "default_branch"] })}
                {Field({ label: "Base URL", path: ["run", "base_url"], mono: true })}{Field({ label: "Health path", path: ["run", "health_path"], mono: true })}
                {Field({ label: "Install command", path: ["run", "install"], mono: true })}{Field({ label: "Build command", path: ["run", "build"], mono: true })}
                {Field({ label: "Start command", path: ["run", "start"], mono: true })}{Field({ label: "Test command", path: ["run", "test"], mono: true })}
              </div>
              <label className="block text-xs text-muted mt-3">Description
                <textarea disabled={!editable} rows={2} className="mt-0.5 w-full border border-line rounded px-2 py-1.5 text-sm text-navy disabled:bg-canvas" value={p.description || ""} onChange={(e) => set(["description"], e.target.value)} /></label>
              <div className="text-xs text-muted mt-3">Stack: {[...(p.stack.languages || []), ...(p.stack.frameworks || []), ...(p.stack.test_frameworks || [])].join(", ") || "not detected"}</div>
              <div className="mt-3 text-sm font-medium">Modules</div>
              <Table head={["Module", "Description", "Risk"]}>
                {(p.modules || []).map((m: any, i: number) => (
                  <tr key={m.name}><td className="py-1 pr-2 font-mono text-xs">{m.name}</td>
                    <td className="pr-2"><input disabled={!editable} className="w-full border border-line rounded px-1.5 py-1 text-xs disabled:bg-canvas" value={m.description} onChange={(e) => set(["modules", String(i), "description"], e.target.value)} /></td>
                    <td><select disabled={!editable} className="border border-line rounded px-1 py-1 text-xs" value={m.risk} onChange={(e) => set(["modules", String(i), "risk"], e.target.value)}><option>low</option><option>medium</option><option>high</option></select></td></tr>
                ))}
              </Table>
              {(p.open_questions || []).length > 0 && (<div className="mt-3 text-xs"><div className="font-medium text-sm">Open questions for you</div><ul className="list-disc pl-4 text-muted">{p.open_questions.map((q: string) => <li key={q}>{q}</li>)}</ul></div>)}
              {(p.risks || []).length > 0 && (<div className="mt-3 text-xs"><div className="font-medium text-sm">Risks spotted</div><ul className="list-disc pl-4 text-muted">{p.risks.map((q: string) => <li key={q}>{q}</li>)}</ul></div>)}
              {checks && (<div className="mt-3 text-xs space-y-1">{checks.map((c) => <div key={c.check}><Badge tone={c.ok ? "teal" : "rose"}>{c.ok ? "ok" : "fix"}</Badge> {c.check}: <span className="text-muted">{c.detail}</span></div>)}</div>)}
              {editable && (
                <div className="mt-4 border-t border-line pt-3 flex items-center gap-2">
                  <input className="flex-1 border border-line rounded px-2 py-1.5 text-sm" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
                  <Btn onClick={confirm} disabled={busy || cur.gaps.length > 0}>Confirm profile</Btn>
                </div>
              )}
              {cur.status === "confirmed" && <div className="mt-3 text-xs text-muted">Confirmed by {cur.confirmed_by} on {fmtDate(cur.confirmed_at)}. Agents now use this profile. To change it, use Revise: a new version needs a new confirmation.</div>}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
