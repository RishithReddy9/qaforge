"use client";
// Step 2: choose the existing project and repository to sync.
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote } from "../components/qf";
import { get, send } from "../lib/api";
import { useToast } from "../lib/toast";

type Opt = { key: string; name: string };
const BLANK = { jira_project: "", name: "", confluence_space: "", github_repo: "", github_branch: "" };

export function WorkspaceStep({ workspaces, onSaved, firstProject = false }: { workspaces: Opt[]; onSaved: (key: string) => void; firstProject?: boolean }) {
  const { toast } = useToast();
  const [choices, setChoices] = useState<any>(null);
  const [form, setForm] = useState(BLANK);
  const [editing, setEditing] = useState("");
  const [branches, setBranches] = useState<Opt[]>([]);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState("");

  useEffect(() => { get("/api/workspaces/choices").then(setChoices).catch((e) => toast(e.message, "error")); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setBranches([]);
    if (!form.github_repo) return;
    let current = true;
    send("/api/connections/discover/github_branches", { repo: form.github_repo }).then((rows) => { if (current) setBranches(rows); }).catch(() => {});
    return () => { current = false; };
  }, [form.github_repo]);

  const set = (k: keyof typeof BLANK, v: string) => setForm((f) => k === "github_repo" && v !== f.github_repo
    ? { ...f, github_repo: v, github_branch: "" } : { ...f, [k]: v });

  const pickProject = (key: string) => setForm((current) => ({ ...(current.jira_project ? BLANK : current), jira_project: key }));

  const edit = async (key: string) => {
    try {
      const w = await get(`/api/workspaces/${key}`);
      setEditing(key);
      setForm(Object.fromEntries(Object.keys(BLANK).map((k) => [k, w[k] || ""])) as typeof BLANK);
    } catch (e: any) { toast(e.message, "error"); }
  };

  const save = async () => {
    setBusy(true);
    setSaveError("");
    try {
      const { jira_project, ...rest } = form;
      const w = editing ? await send(`/api/workspaces/${editing}`, rest, "PATCH") : await send("/api/workspaces", { jira_project, ...rest });
      toast(`Workspace ${w.key} saved. Its data is being fetched now.`, "success");
      setForm(BLANK); setEditing("");
      onSaved(w.key);
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : "Could not save the workspace.");
    } finally {
      setBusy(false);
    }
  };

  const field = (k: keyof typeof BLANK, label: string, options: Opt[], placeholder = "") => (
    <div className="space-y-1.5">
      <Label htmlFor={k}>{label}</Label>
      {options.length ? (
        <NativeSelect id={k} className="w-full" value={form[k]} onChange={(e) => set(k, e.target.value)}>
          <option value="">Choose {label.toLowerCase()}</option>
          {form[k] && !options.some((o) => o.key === form[k]) && <option value={form[k]}>{form[k]}</option>}
          {options.map((o) => <option key={o.key} value={o.key}>{o.name}{o.key !== o.name ? ` (${o.key})` : ""}</option>)}
        </NativeSelect>
      ) : <Input id={k} value={form[k]} placeholder={placeholder} onChange={(e) => set(k, e.target.value)} />}
    </div>
  );

  const taken = new Set(workspaces.map((w) => w.key));
  const incomplete = (!editing && !form.jira_project)
    || ![form.confluence_space, form.github_repo, form.github_branch].every((value) => value.trim());
  return (
    <div className="space-y-4">
      {!firstProject && <Card><CardHeader><CardTitle>Workspaces</CardTitle></CardHeader><CardContent>
        {!workspaces.length ? <Empty>No workspace yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Jira project</TableHead><TableHead>Name</TableHead><TableHead><span className="sr-only">Actions</span></TableHead></TableRow></TableHeader><TableBody>
            {workspaces.map((w) => (
              <TableRow key={w.key}>
                <TableCell data-label="Jira project" className="font-mono text-xs font-bold">{w.key}</TableCell>
                <TableCell data-label="Name">{w.name}</TableCell>
                <TableCell className="text-right"><Button size="sm" variant="outline" onClick={() => edit(w.key)}>Edit mapping</Button></TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>}

      <Card><CardHeader><CardTitle>{editing ? `Edit ${editing}` : "Create a workspace"}</CardTitle></CardHeader><CardContent>
        <ErrorNote error={saveError} />
        {choices?.errors?.length > 0 && <ul className="mb-3 text-sm text-rose">{choices.errors.map((e: string) => <li key={e}>{e}</li>)}</ul>}
        {!editing && (
          <div className="mb-4 max-w-md space-y-1.5">
            <Label htmlFor="jira_project">Jira project</Label>
            <NativeSelect id="jira_project" className="w-full" value={form.jira_project} onChange={(e) => pickProject(e.target.value)}>
              <option value="">Choose…</option>
              {(choices?.jira_projects || []).map((p: Opt) => <option key={p.key} value={p.key} disabled={taken.has(p.key)}>{p.name} ({p.key}){taken.has(p.key) ? " — already a workspace" : ""}</option>)}
            </NativeSelect>
          </div>
        )}
        {(firstProject || form.jira_project || editing) && (
          <>
            <p className="mb-3 text-sm text-muted-foreground">QAForge reads code and discovers test workflows from the GitHub repository you choose.</p>
            <div className="grid gap-3 md:grid-cols-2">
              <div className="space-y-1.5"><Label htmlFor="name">Workspace name</Label><Input id="name" maxLength={200} value={form.name} onChange={(e) => set("name", e.target.value)} /></div>
              {field("confluence_space", "Confluence space", choices?.confluence_spaces || [])}
              {field("github_repo", "GitHub repository", choices?.github_repos || [], "owner/name")}
              {field("github_branch", "Branch", branches, "main")}
            </div>
            <div className="mt-4 flex gap-2">
              <Button disabled={busy || incomplete} onClick={save}>{busy ? "Checking and saving…" : firstProject ? "Create and open workspace" : editing ? "Save all" : "Create workspace"}</Button>
              {editing && <Button variant="outline" onClick={() => { setEditing(""); setForm(BLANK); }}>Cancel</Button>}
            </div>
          </>
        )}
      </CardContent></Card>
    </div>
  );
}
