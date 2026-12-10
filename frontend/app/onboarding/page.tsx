"use client";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { NativeSelect } from "@/components/ui/native-select";
import { useEffect, useState } from "react";
import { fmtDate, get, send } from "../lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, PageHeader } from "../components/qf";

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
    return (<label className="block text-xs text-muted-foreground">{label}
      <Input disabled={!editable} className={`mt-0.5 w-full border border-border rounded px-2 py-1.5 text-sm text-heading disabled:bg-muted ${mono ? "font-mono" : ""}`} value={v} onChange={(e) => set(path, e.target.value)} /></label>);
  };

  return (
    <div className="space-y-5">
      <PageHeader title="Application onboarding" kicker="Done once per application: QAForge drafts the profile from the code, a person confirms it, every agent then uses it" />
      <ErrorNote error={err} />
      <div className="grid grid-cols-3 gap-5">
        <div className="space-y-5">
          <Card><CardHeader><CardTitle>Applications</CardTitle></CardHeader><CardContent>
            {!apps.length ? <Empty>No application onboarded yet.</Empty> : (
              <div className="space-y-1">{apps.map((a) => (
                <div key={a.app_key} className="border border-border rounded-lg px-3 py-2 text-sm">
                  <div className="flex items-center gap-2"><span className="font-medium flex-1">{a.app_key}</span>
                    <Badge variant={a.state === "confirmed" ? "teal" : "amber"}>{a.state === "confirmed" ? `confirmed v${a.active_version}` : "draft"}</Badge></div>
                  <div className="text-[11px] text-muted-foreground">{a.confirmed_by ? `confirmed by ${a.confirmed_by} · ${fmtDate(a.confirmed_at)}` : "not confirmed yet"}</div>
                  <div className="flex gap-1.5 mt-1.5">
                    {a.draft_id && <Button size="sm" variant="outline" onClick={() => open(a.draft_id)}>Open draft v{a.draft_version}</Button>}
                    {a.active_id && <Button size="sm" variant="ghost" onClick={() => open(a.active_id)}>View confirmed</Button>}
                    {a.active_id && !a.draft_id && <Button size="sm" variant="ghost" onClick={() => act(async () => { const d = await send(`/api/onboarding/apps/${a.app_key}/revise`); await load(); setCur(d); })}>Revise</Button>}
                    {a.active_id && <Button size="sm" variant="ghost" onClick={() => act(async () => setDrift(await get(`/api/onboarding/apps/${a.app_key}/drift`)))}>Check drift</Button>}
                  </div>
                </div>))}
              </div>
            )}
            {drift && (<div className="mt-3 text-sm"><Badge variant={drift.drifted ? "amber" : "teal"}>{drift.drifted ? "code has changed since onboarding" : "no drift"}</Badge>
              <ul className="mt-1 text-xs text-muted-foreground list-disc pl-4">{drift.changes.map((c: string) => <li key={c}>{c}</li>)}</ul></div>)}
          </CardContent></Card>
          <Card><CardHeader><CardTitle>Onboard a new application</CardTitle></CardHeader><CardContent>
            <div className="space-y-2 text-sm">
              <Input className="w-full border border-border rounded px-2 py-1.5" placeholder="Short key, e.g. PAY" value={form.app_key} onChange={(e) => setForm({ ...form, app_key: e.target.value })} />
              <Input className="w-full border border-border rounded px-2 py-1.5" placeholder="Name (optional)" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              <Input className="w-full border border-border rounded px-2 py-1.5 font-mono text-xs" placeholder="Folder with the source code" value={form.path} onChange={(e) => setForm({ ...form, path: e.target.value })} />
              <Input className="w-full border border-border rounded px-2 py-1.5" placeholder="Base URL of the running app (optional)" value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} />
              <Button disabled={busy || !form.app_key || !form.path} onClick={() => act(async () => { const d = await send("/api/onboarding/apps/draft", form); await load(); setCur(d); })}>Scan and draft profile</Button>
              <div className="text-[11px] text-muted-foreground">QAForge reads file names, manifests and route declarations only. It never reads .env files, keys or certificates. Allowed folders: {roots.join(", ") || "…"}</div>
            </div>
          </CardContent></Card>
        </div>

        <div className="col-span-2">
          {!cur ? <Card><CardContent><Empty>Open a draft or onboard an application.</Empty></CardContent></Card> : (
            <Card><CardHeader><CardTitle>{`${cur.app_key}: version ${cur.version} (${cur.status})`}</CardTitle><CardAction>{editable && <div className="flex gap-2">
              <Button variant="outline" onClick={save} disabled={busy}>Save</Button>
              <Button variant="outline" onClick={() => act(async () => setChecks(await send(`/api/onboarding/profiles/${cur.id}/verify`, { check_url: true })))}>Verify</Button></div>}</CardAction></CardHeader><CardContent>
              {cur.gaps.length > 0 && editable && <div className="text-sm text-amber mb-3">Still needed before you can confirm: {cur.gaps.join("; ")}</div>}
              <div className="grid grid-cols-2 gap-3">
                {Field({ label: "Name", path: ["name"] })}{Field({ label: "Source folder", path: ["repo", "local_path"], mono: true })}
                {Field({ label: "Repository URL", path: ["repo", "url"], mono: true })}{Field({ label: "Default branch", path: ["repo", "default_branch"] })}
                {Field({ label: "Base URL", path: ["run", "base_url"], mono: true })}{Field({ label: "Health path", path: ["run", "health_path"], mono: true })}
                {Field({ label: "Install command", path: ["run", "install"], mono: true })}{Field({ label: "Build command", path: ["run", "build"], mono: true })}
                {Field({ label: "Start command", path: ["run", "start"], mono: true })}{Field({ label: "Test command", path: ["run", "test"], mono: true })}
              </div>
              <label className="block text-xs text-muted-foreground mt-3">Description
                <Textarea disabled={!editable} rows={2} className="mt-0.5 w-full border border-border rounded px-2 py-1.5 text-sm text-heading disabled:bg-muted" value={p.description || ""} onChange={(e) => set(["description"], e.target.value)} /></label>
              <div className="text-xs text-muted-foreground mt-3">Stack: {[...(p.stack.languages || []), ...(p.stack.frameworks || []), ...(p.stack.test_frameworks || [])].join(", ") || "not detected"}</div>
              <div className="mt-3 text-sm font-medium">Modules</div>
              <Table><TableHeader><TableRow><TableHead>Module</TableHead><TableHead>Description</TableHead><TableHead>Risk</TableHead></TableRow></TableHeader><TableBody>
                {(p.modules || []).map((m: any, i: number) => (
                  <TableRow key={m.name}><TableCell className="py-1 pr-2 font-mono text-xs">{m.name}</TableCell>
                    <TableCell className="pr-2"><Input disabled={!editable} className="w-full border border-border rounded px-1.5 py-1 text-xs disabled:bg-muted" value={m.description} onChange={(e) => set(["modules", String(i), "description"], e.target.value)} /></TableCell>
                    <TableCell><NativeSelect disabled={!editable} className="border border-border rounded px-1 py-1 text-xs" value={m.risk} onChange={(e) => set(["modules", String(i), "risk"], e.target.value)}><option>low</option><option>medium</option><option>high</option></NativeSelect></TableCell></TableRow>
                ))}
              </TableBody></Table>
              {(p.open_questions || []).length > 0 && (<div className="mt-3 text-xs"><div className="font-medium text-sm">Open questions for you</div><ul className="list-disc pl-4 text-muted-foreground">{p.open_questions.map((q: string) => <li key={q}>{q}</li>)}</ul></div>)}
              {(p.risks || []).length > 0 && (<div className="mt-3 text-xs"><div className="font-medium text-sm">Risks spotted</div><ul className="list-disc pl-4 text-muted-foreground">{p.risks.map((q: string) => <li key={q}>{q}</li>)}</ul></div>)}
              {checks && (<div className="mt-3 text-xs space-y-1">{checks.map((c) => <div key={c.check}><Badge variant={c.ok ? "teal" : "rose"}>{c.ok ? "ok" : "fix"}</Badge> {c.check}: <span className="text-muted-foreground">{c.detail}</span></div>)}</div>)}
              {editable && (
                <div className="mt-4 border-t border-border pt-3 flex items-center gap-2">
                  <Input className="flex-1 border border-border rounded px-2 py-1.5 text-sm" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
                  <Button onClick={confirm} disabled={busy || cur.gaps.length > 0}>Confirm profile</Button>
                </div>
              )}
              {cur.status === "confirmed" && <div className="mt-3 text-xs text-muted-foreground">Confirmed by {cur.confirmed_by} on {fmtDate(cur.confirmed_at)}. Agents now use this profile. To change it, use Revise: a new version needs a new confirmation.</div>}
            </CardContent></Card>
          )}
        </div>
      </div>
    </div>
  );
}
