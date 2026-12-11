"use client";
// Step 2: pick a Jira project; QAForge suggests the matching Confluence space and repository; save them all at once.
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty } from "../components/qf";
import { get, send } from "../lib/api";
import { useToast } from "../lib/toast";

type Opt = { key: string; name: string };
const BLANK = { jira_project: "", name: "", confluence_space: "", github_repo: "", github_workflow: "", github_branch: "", source_path: "", app_url: "", critical_modules: "" };

export function WorkspaceStep({ workspaces, onSaved }: { workspaces: Opt[]; onSaved: (key: string) => void }) {
  const { toast } = useToast();
  const [choices, setChoices] = useState<any>(null);
  const [form, setForm] = useState(BLANK);
  const [editing, setEditing] = useState("");
  const [suggested, setSuggested] = useState<string[]>([]);
  const [workflows, setWorkflows] = useState<Opt[]>([]);
  const [branches, setBranches] = useState<Opt[]>([]);
  const [busy, setBusy] = useState(false);
  const [ownFolder, setOwnFolder] = useState(false);
  const [internal, setInternal] = useState(false);
  const [check, setCheck] = useState<{ key: string; items: { title: string; ok: boolean; detail: string }[] | null } | null>(null);

  const checkGitHub = async (key: string) => {
    setCheck({ key, items: null });
    try { setCheck({ key, items: await get(`/api/workspaces/${key}/github-check`) }); }
    catch (e: any) { toast(e.message, "error"); setCheck(null); }
  };

  useEffect(() => { get("/api/workspaces/choices").then(setChoices).catch((e) => toast(e.message, "error")); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setWorkflows([]); setBranches([]);
    if (!form.github_repo) return;
    send("/api/connections/discover/github_workflows", { repo: form.github_repo }).then(setWorkflows).catch(() => {});
    send("/api/connections/discover/github_branches", { repo: form.github_repo }).then(setBranches).catch(() => {});
  }, [form.github_repo]);

  const set = (k: keyof typeof BLANK, v: string) => { setForm((f) => ({ ...f, [k]: v })); setSuggested((s) => s.filter((x) => x !== k)); };

  const pickProject = async (key: string) => {
    setForm({ ...BLANK, jira_project: key });
    setSuggested([]);
    setInternal(false);
    if (!key) return;
    try {
      const r = await get(`/api/workspaces/suggest?jira_project=${encodeURIComponent(key)}`);
      const found = Object.entries<any>(r.suggested).filter(([, v]) => v);
      setForm({ ...BLANK, jira_project: key, name: r.name, ...Object.fromEntries(found) });
      setSuggested(found.map(([k]) => k));
    } catch (e: any) { toast(e.message, "error"); }
  };

  const edit = async (key: string) => {
    try {
      const w = await get(`/api/workspaces/${key}`);
      setEditing(key); setSuggested([]); setInternal(!!w.internal_only);
      setForm(Object.fromEntries(Object.keys(BLANK).map((k) => [k, Array.isArray(w[k]) ? w[k].join(", ") : w[k] || ""])) as typeof BLANK);
    } catch (e: any) { toast(e.message, "error"); }
  };

  const save = async () => {
    setBusy(true);
    try {
      const { jira_project, critical_modules, ...fields } = form;
      const rest = { ...fields, internal_only: internal, critical_modules: critical_modules.split(",").map((m) => m.trim()).filter(Boolean) };
      const w = editing ? await send(`/api/workspaces/${editing}`, rest, "PATCH") : await send("/api/workspaces", { jira_project, ...rest });
      toast(`Workspace ${w.key} saved. Its data is being fetched now.`, "success");
      setForm(BLANK); setEditing(""); setSuggested([]);
      onSaved(w.key);
    } catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };

  const field = (k: keyof typeof BLANK, label: string, options: Opt[], placeholder = "") => (
    <div className="space-y-1.5">
      <Label htmlFor={k}>{label} {suggested.includes(k) && <Badge variant="indigo">suggested</Badge>}</Label>
      {options.length ? (
        <NativeSelect id={k} className="w-full" value={form[k]} onChange={(e) => set(k, e.target.value)}>
          <option value="">Not set</option>
          {form[k] && !options.some((o) => o.key === form[k]) && <option value={form[k]}>{form[k]}</option>}
          {options.map((o) => <option key={o.key} value={o.key}>{o.name}{o.key !== o.name ? ` (${o.key})` : ""}</option>)}
        </NativeSelect>
      ) : <Input id={k} value={form[k]} placeholder={placeholder} onChange={(e) => set(k, e.target.value)} />}
    </div>
  );

  const taken = new Set(workspaces.map((w) => w.key));
  return (
    <div className="space-y-4">
      <Card><CardHeader><CardTitle>Workspaces</CardTitle></CardHeader><CardContent>
        {!workspaces.length ? <Empty>No workspace yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Jira project</TableHead><TableHead>Name</TableHead><TableHead><span className="sr-only">Actions</span></TableHead></TableRow></TableHeader><TableBody>
            {workspaces.map((w) => (
              <TableRow key={w.key}>
                <TableCell data-label="Jira project" className="font-mono text-xs font-bold">{w.key}</TableCell>
                <TableCell data-label="Name">{w.name}</TableCell>
                <TableCell className="text-right">
                  <div className="flex flex-wrap justify-end gap-2">
                    <Button size="sm" variant="outline" onClick={() => checkGitHub(w.key)}>Check GitHub</Button>
                    <Button size="sm" variant="outline" onClick={() => edit(w.key)}>Edit mapping</Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>

      {check && (
        <Card><CardHeader><CardTitle>GitHub check · {check.key}</CardTitle></CardHeader><CardContent>
          {!check.items ? <p role="status" className="text-sm text-muted-foreground">Checking the token, the workflow and the latest run…</p> : (
            <ul className="space-y-2" role="status">
              {check.items.map((c) => (
                <li key={c.title} className="flex items-start gap-2.5 text-sm">
                  <Badge variant={c.ok ? "teal" : "rose"} className="mt-0.5 shrink-0">{c.ok ? "ok" : "missing"}</Badge>
                  <div className="min-w-0"><div className="font-semibold text-heading">{c.title}</div><div className="break-words text-muted-foreground">{c.detail}</div></div>
                </li>
              ))}
            </ul>
          )}
        </CardContent></Card>
      )}

      <Card><CardHeader><CardTitle>{editing ? `Edit ${editing}` : "Create a workspace"}</CardTitle></CardHeader><CardContent>
        {choices?.errors?.length > 0 && <ul className="mb-3 text-sm text-rose">{choices.errors.map((e: string) => <li key={e}>{e}</li>)}</ul>}
        {!editing && (
          <div className="mb-4 max-w-md space-y-1.5">
            <Label htmlFor="jira_project">1. Pick a Jira project</Label>
            <NativeSelect id="jira_project" className="w-full" value={form.jira_project} onChange={(e) => pickProject(e.target.value)}>
              <option value="">Choose…</option>
              {(choices?.jira_projects || []).map((p: Opt) => <option key={p.key} value={p.key} disabled={taken.has(p.key)}>{p.name} ({p.key}){taken.has(p.key) ? " — already a workspace" : ""}</option>)}
            </NativeSelect>
          </div>
        )}
        {(form.jira_project || editing) && (
          <>
            {!editing && <p className="mb-3 text-sm text-muted-foreground">2. Check what belongs with it. Suggestions are matched on the project key and name.</p>}
            <div className="grid gap-3 md:grid-cols-2">
              <div className="space-y-1.5"><Label htmlFor="name">Workspace name</Label><Input id="name" maxLength={200} value={form.name} onChange={(e) => set("name", e.target.value)} /></div>
              {field("confluence_space", "Confluence space", choices?.confluence_spaces || [])}
              {field("github_repo", "GitHub repository (required)", choices?.github_repos || [], "owner/name")}
              {field("github_workflow", "Workflow file", workflows, "ui-tests.yml")}
              {field("github_branch", "Branch", branches, "main")}
              <div className="space-y-1.5"><Label htmlFor="app_url">Application URL (required)</Label><Input id="app_url" type="url" maxLength={500} placeholder="https://your-app.example.com" value={form.app_url} onChange={(e) => set("app_url", e.target.value)} /></div>
              <div className="space-y-1.5"><Label htmlFor="critical_modules">Critical modules (optional, comma separated)</Label><Input id="critical_modules" placeholder="billing, accounts.*" value={form.critical_modules} onChange={(e) => set("critical_modules", e.target.value)} /></div>
              <label className="flex items-start gap-2 text-sm md:col-span-2">
                <Checkbox className="mt-0.5" checked={internal} onCheckedChange={(v) => setInternal(v === true)} />
                <span>Keep this workspace&apos;s data on internal model providers<span className="block text-xs text-muted-foreground">Nothing from it is ever sent to Groq or Gemini, even when external fallback is on.</span></span>
              </label>
              <div className="space-y-1.5 md:col-span-2">
                <p className="text-xs text-muted-foreground">QAForge downloads the repository itself and updates it on every sync. You do not need to clone anything.</p>
                {ownFolder || form.source_path ? (
                  <>
                    <Label htmlFor="source_path">Folder containing your code (used instead of the repository; QAForge never updates it)</Label>
                    <Input id="source_path" className="font-mono text-xs" value={form.source_path} onChange={(e) => set("source_path", e.target.value)} placeholder="Leave empty to download from the repository" />
                  </>
                ) : <Button type="button" size="xs" variant="ghost" onClick={() => setOwnFolder(true)}>Use a folder on this server instead</Button>}
              </div>
            </div>
            <div className="mt-4 flex gap-2">
              <Button disabled={busy || !form.github_repo.trim() || !form.app_url.trim()} onClick={save}>{busy ? "Checking and saving…" : editing ? "Save all" : "Create workspace"}</Button>
              {editing && <Button variant="outline" onClick={() => { setEditing(""); setForm(BLANK); }}>Cancel</Button>}
            </div>
          </>
        )}
      </CardContent></Card>
    </div>
  );
}
