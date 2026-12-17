"use client";
// Step 4 (optional): QAForge reads the workspace's code and drafts a profile of the application; a person corrects and confirms it.
// The key and the folder come from the workspace, so there is nothing to type twice.
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { Empty } from "../components/qf";
import { fmtDate, get, send } from "../lib/api";

const FIELDS: [string, string[], boolean?][] = [
  ["Name", ["name"]],
  ["Base URL of the running app", ["run", "base_url"], true], ["Health path", ["run", "health_path"], true], ["Install command", ["run", "install"], true],
  ["Build command", ["run", "build"], true], ["Start command", ["run", "start"], true], ["Test command", ["run", "test"], true],
];

export function DescribeStep({ workspaces, selected, onSaved }: { workspaces: { key: string; name: string }[]; selected: string; onSaved: () => void }) {
  const [key, setKey] = useState(selected);
  const [app, setApp] = useState<any>(null);            // this workspace's entry in the list of described applications
  const [cur, setCur] = useState<any>(null);            // the profile being viewed or edited
  const [drift, setDrift] = useState<any>(null);
  const [checks, setChecks] = useState<any[] | null>(null);
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const current = workspaces.some((workspace) => workspace.key === key) ? key : "";
  const selection = useRef(current);

  useEffect(() => { if (selected) setKey(selected); }, [selected]);

  const load = useCallback(async (ws: string) => {
    const apps = await get<any[]>("/api/onboarding/apps");
    const found = apps.find((a) => a.app_key === ws) || null;
    const id = found?.draft_id || found?.active_id;
    const profile = id ? await get(`/api/onboarding/profiles/${id}`) : null;
    if (selection.current === ws) {
      setApp(found);
      setCur(profile);
    }
  }, []);
  useEffect(() => {
    selection.current = current;
    setApp(null); setCur(null);
    if (!current) return;
    setErr(""); setDrift(null); setChecks(null);
    load(current).catch((e) => setErr(e.message));
  }, [current, load]);

  const act = async (fn: () => Promise<any>) => {
    setErr(""); setBusy(true);
    try { await fn(); } catch (e: any) { setErr(e.message); }
    setBusy(false);
  };
  const draft = () => act(async () => { await send("/api/onboarding/apps/draft", { app_key: current, name: workspaces.find((w) => w.key === current)?.name || "" }); await load(current); });
  const save = async () => setCur(await send(`/api/onboarding/profiles/${cur.id}`, { profile: cur.profile }, "PUT"));
  const confirm = () => act(async () => { await save(); await send(`/api/onboarding/profiles/${cur.id}/confirm`, { note }); await load(current); onSaved(); });

  if (!workspaces.length) return <Card><CardContent><Empty>Create a workspace first.</Empty></CardContent></Card>;
  const p = cur?.profile;
  const editable = cur?.status === "draft";
  const set = (path: string[], v: any) => {
    const next = JSON.parse(JSON.stringify(p));
    let o = next;
    path.slice(0, -1).forEach((k) => (o = o[k]));
    o[path[path.length - 1]] = v;
    setCur({ ...cur, profile: next });
  };
  const liveGaps = p ? [
    ...(!String(p.name || "").trim() ? ["Application name"] : []),
    ...(!(p.repo?.local_path || p.repo?.url) ? ["The code (a repository or a folder)"] : []),
    ...(!String(p.run?.test || "").trim() ? ["Command that runs the tests"] : []),
    ...(!String(p.run?.base_url || "").trim() ? ["Base URL of the app under test"] : []),
    ...(!(p.modules || []).some((m: any) => String(m?.name || "").trim()) ? ["At least one module"] : []),
  ] : (cur?.gaps || []);
  const addModule = () => set(["modules"], [...(p.modules || []), { name: "", path: "", description: "", risk: "low" }]);
  const removeModule = (idx: number) => set(["modules"], (p.modules || []).filter((_: any, i: number) => i !== idx));
  // p is undefined until a profile has loaded (or when the workspace has none yet): these run on every render
  const users: any[] = p?.test_users || [];
  const setAuth = (k: string, v: string) => set(["auth"], { type: "unknown", notes: "", ...(p?.auth || {}), [k]: v });
  const setUser = (i: number, k: string, v: string) => set(["test_users"], users.map((u, j) => (j === i ? { ...u, [k]: v } : u)));

  return (
    <div className="space-y-4">
      <Card><CardHeader><CardTitle>Describe the application (optional)</CardTitle></CardHeader><CardContent>
        <p className="mb-4 text-sm text-muted-foreground">QAForge reads the workspace&apos;s code (file names, manifests and route declarations, never .env files or keys) and drafts what the application is: stack, modules and their risk, how to run its tests. You correct it and confirm it once; the agents then use it when they write tests.</p>
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-full max-w-sm space-y-1.5">
            <Label htmlFor="describe-ws">Workspace</Label>
            <NativeSelect id="describe-ws" className="w-full" value={current} onChange={(e) => setKey(e.target.value)}>
              <option value="">Choose a workspace</option>
              {workspaces.map((w) => <option key={w.key} value={w.key}>{w.key} · {w.name}</option>)}
            </NativeSelect>
          </div>
          {current && !app && <Button disabled={busy} onClick={draft}>{busy ? "Reading the code…" : "Read the code and draft it"}</Button>}
          {app?.active_id && !app.draft_id && (
            <>
              <Button variant="outline" disabled={busy} onClick={() => act(async () => { await send(`/api/onboarding/apps/${current}/revise`); await load(current); })}>Revise</Button>
              <Button variant="ghost" disabled={busy} onClick={() => act(async () => setDrift(await get(`/api/onboarding/apps/${current}/drift`)))}>Has the code changed?</Button>
            </>
          )}
          {app?.draft_id && <Button variant="ghost" disabled={busy} onClick={draft}>Read the code again</Button>}
        </div>
        {err && <p role="alert" className="mt-3 text-sm text-rose">{err}</p>}
        {drift && (
          <div className="mt-3 text-sm">
            <Badge variant={drift.drifted ? "amber" : "teal"}>{drift.drifted ? "the code has changed since this was confirmed" : "no changes"}</Badge>
            <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">{drift.changes.map((c: string) => <li key={c}>{c}</li>)}</ul>
          </div>
        )}
      </CardContent></Card>

      {cur && (
        <Card>
          <CardHeader>
            <CardTitle>{`${cur.app_key}: version ${cur.version} (${cur.status})`}</CardTitle>
            {editable && (
              <CardAction className="flex gap-2">
                <Button size="sm" variant="outline" disabled={busy} onClick={() => act(save)}>Save draft</Button>
                <Button size="sm" variant="outline" disabled={busy} onClick={() => act(async () => { await save(); setChecks(await send(`/api/onboarding/profiles/${cur.id}/verify`, { check_url: true })); })}>Verify</Button>
              </CardAction>
            )}
          </CardHeader>
          <CardContent>
            {editable && liveGaps.length > 0 && <p className="mb-3 text-sm text-amber">Still needed before you can confirm: {liveGaps.join("; ")}</p>}
            <p className="mb-4 rounded-lg bg-muted px-3 py-2 text-sm">
              {cur.code_downloaded && p.repo.url
                ? <><b className="text-heading">Code read from:</b> {p.repo.url.replace(/^https?:\/\/[^/]+\//, "").replace(/\.git$/, "")}{p.repo.default_branch ? ` (${p.repo.default_branch})` : ""}</>
                : <><b className="text-heading">Folder containing your code:</b> <code className="break-all text-xs">{p.repo.local_path || "not set"}</code></>}
            </p>
            <div className="grid gap-3 md:grid-cols-2">
              {FIELDS.map(([label, path, mono]) => (
                <div key={label} className="space-y-1.5">
                  <Label htmlFor={`p-${path.join("-")}`}>{label}</Label>
                  <Input id={`p-${path.join("-")}`} disabled={!editable} className={mono ? "font-mono text-xs" : ""}
                    value={path.reduce((o: any, k) => o?.[k], p) ?? ""} onChange={(e) => set(path, e.target.value)} />
                </div>
              ))}
              <div className="space-y-1.5 md:col-span-2">
                <Label htmlFor="p-description">Description</Label>
                <Textarea id="p-description" rows={2} disabled={!editable} value={p.description || ""} onChange={(e) => set(["description"], e.target.value)} />
              </div>
            </div>
            <p className="mt-3 text-xs text-muted-foreground">Stack: {[...(p.stack.languages || []), ...(p.stack.frameworks || []), ...(p.stack.test_frameworks || [])].join(", ") || "not detected"}</p>
            <div className="mt-4 flex items-center justify-between gap-2">
              <div className="text-sm font-semibold text-heading">Modules</div>
              {editable && <Button type="button" size="sm" variant="outline" disabled={busy} onClick={addModule}>Add module</Button>}
            </div>
            <Table><TableHeader><TableRow><TableHead>Module</TableHead><TableHead>Description</TableHead><TableHead>Risk</TableHead>{editable && <TableHead className="w-16" />}</TableRow></TableHeader><TableBody>
              {(p.modules || []).map((m: any, i: number) => (
                <TableRow key={i}>
                  <TableCell data-label="Module" className="font-mono text-xs">
                    {editable
                      ? <Input aria-label={`Module name ${i + 1}`} className="font-mono text-xs" placeholder="e.g. refunds" value={m.name || ""} onChange={(e) => set(["modules", String(i), "name"], e.target.value)} />
                      : m.name}
                  </TableCell>
                  <TableCell data-label="Description"><Input aria-label={`Description of ${m.name || `module ${i + 1}`}`} disabled={!editable} value={m.description} onChange={(e) => set(["modules", String(i), "description"], e.target.value)} /></TableCell>
                  <TableCell data-label="Risk"><NativeSelect aria-label={`Risk of ${m.name || `module ${i + 1}`}`} size="sm" disabled={!editable} value={m.risk} onChange={(e) => set(["modules", String(i), "risk"], e.target.value)}><option>low</option><option>medium</option><option>high</option></NativeSelect></TableCell>
                  {editable && (
                    <TableCell><Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => removeModule(i)}>Remove</Button></TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody></Table>
            <div className="mt-6 space-y-3 border-t pt-4" aria-labelledby="signin-heading">
              <div id="signin-heading" className="text-sm font-semibold text-heading">How tests sign in</div>
              <p className="text-xs text-muted-foreground">Generated tests use exactly this. List only synthetic test accounts, never a real person.</p>
              <div className="grid gap-3 md:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="p-auth-type">Sign-in method</Label>
                  <NativeSelect id="p-auth-type" className="w-full" disabled={!editable} value={p.auth?.type || "unknown"} onChange={(e) => setAuth("type", e.target.value)}>
                    <option value="unknown">Not known yet</option><option value="none">No sign-in</option><option value="header">A request header</option>
                    <option value="session">A login form (session cookie)</option><option value="token">A bearer token</option>
                  </NativeSelect>
                </div>
                <div className="space-y-1.5 md:col-span-2">
                  <Label htmlFor="p-auth-notes">How, in one sentence</Label>
                  <Input id="p-auth-notes" disabled={!editable} placeholder="e.g. Send X-User: <username> on every API call" value={p.auth?.notes || ""} onChange={(e) => setAuth("notes", e.target.value)} />
                </div>
              </div>
              <div className="flex items-center justify-between gap-2">
                <div className="text-sm font-semibold text-heading">Test users</div>
                {editable && <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => set(["test_users"], [...users, { name: "", role: "", notes: "" }])}>Add test user</Button>}
              </div>
              {users.length === 0 ? <p className="text-xs text-muted-foreground">None listed. Tests then only know the users they can find in the code.</p> : (
                <Table><TableHeader><TableRow><TableHead>Username</TableHead><TableHead>Role</TableHead><TableHead>Notes</TableHead>{editable && <TableHead className="w-16" />}</TableRow></TableHeader><TableBody>
                  {users.map((u, i) => (
                    <TableRow key={i}>
                      <TableCell data-label="Username"><Input aria-label={`Username of test user ${i + 1}`} className="font-mono text-xs" disabled={!editable} value={u.name || ""} onChange={(e) => setUser(i, "name", e.target.value)} /></TableCell>
                      <TableCell data-label="Role"><Input aria-label={`Role of ${u.name || `test user ${i + 1}`}`} disabled={!editable} placeholder="e.g. manager" value={u.role || ""} onChange={(e) => setUser(i, "role", e.target.value)} /></TableCell>
                      <TableCell data-label="Notes"><Input aria-label={`Notes on ${u.name || `test user ${i + 1}`}`} disabled={!editable} value={u.notes || ""} onChange={(e) => setUser(i, "notes", e.target.value)} /></TableCell>
                      {editable && <TableCell><Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => set(["test_users"], users.filter((_, j) => j !== i))}>Remove</Button></TableCell>}
                    </TableRow>
                  ))}
                </TableBody></Table>
              )}
            </div>
            {[["Open questions for you", p.open_questions], ["Risks spotted", p.risks]].map(([title, list]: any) => list?.length > 0 && (
              <div key={title} className="mt-3 text-xs">
                <div className="text-sm font-semibold text-heading">{title}</div>
                <ul className="list-disc pl-5 text-muted-foreground">{list.map((q: string) => <li key={q}>{q}</li>)}</ul>
              </div>
            ))}
            {checks && <ul className="mt-3 space-y-1 text-xs">{checks.map((c) => <li key={c.check}><Badge variant={c.ok ? "teal" : "rose"}>{c.ok ? "ok" : "fix"}</Badge> {c.check}: <span className="text-muted-foreground">{c.detail}</span></li>)}</ul>}
            {editable && (
              <div className="mt-4 flex flex-wrap items-center gap-2 border-t pt-4">
                <Input aria-label="Note" className="min-w-48 flex-1" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
                <Button disabled={busy || liveGaps.length > 0} onClick={confirm}>Confirm profile</Button>
              </div>
            )}
            {cur.status === "confirmed" && <p className="mt-3 text-xs text-muted-foreground">Confirmed by {cur.confirmed_by} on {fmtDate(cur.confirmed_at)}. The agents use this profile. To change it, use Revise.</p>}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
