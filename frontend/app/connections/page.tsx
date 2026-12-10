"use client";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { useEffect, useState } from "react";
import { get, send } from "../lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorNote, Meter, PageHeader, SkeletonRows } from "../components/qf";
import { useToast } from "../lib/toast";

type Opt = { key: string; name: string };
const inp = "w-full rounded border border-border px-2 py-1 text-sm";

export default function Connections() {
  const [st, setSt] = useState<any>(null);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [lists, setLists] = useState<Record<string, Opt[]>>({});
  const [msg, setMsg] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { toast } = useToast();

  const load = () => get("/api/connections").then((s) => {
    setSt(s);
    const v: Record<string, string> = {};
    Object.values<any>(s).forEach((sys) => Object.entries<any>(sys).forEach(([k, r]) => { if (r.kind !== "secret") v[k] = r.value || ""; }));
    setVals(v);
  }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);

  const act = async (fn: () => Promise<any>) => { setErr(null); setBusy(true); try { await fn(); } catch (e: any) { setErr(String(e.message || e)); } setBusy(false); };
  const set = (k: string, v: string) => setVals((o) => ({ ...o, [k]: v }));
  const pick = (what: string, extra: any = {}) => act(async () => setLists((l) => ({ ...l, [what]: [] })) as any).then(() =>
    act(async () => { const r = await send(`/api/connections/discover/${what}`, { values: vals, ...extra }); setLists((l) => ({ ...l, [what]: r })); }));
  const test = (sys: string) => act(async () => { const r = await send(`/api/connections/test/${sys}`, { values: vals }); setMsg((m) => ({ ...m, [sys]: (r.ok ? "OK: " : "Problem: ") + r.detail })); toast(`${sys}: ${r.detail}`, r.ok ? "success" : "error"); });
  const save = (keys: string[]) => act(async () => {
    const v: Record<string, string> = {}; keys.forEach((k) => { if (vals[k] !== undefined) v[k] = vals[k]; });
    await send("/api/connections", { values: v }, "PUT"); await load(); setMsg((m) => ({ ...m, saved: "Saved and applied. No restart needed." })); toast("Saved and applied. No restart needed.", "success");
  });

  const secret = (k: string, label: string) => (
    <label className="block text-sm">{label} {st?.[k.startsWith("ATL") ? "jira" : k.startsWith("TEST") ? "testrail" : "github"]?.[k]?.set && <Badge variant="teal">saved</Badge>}
      <Input type="password" className={inp} placeholder="leave blank to keep the saved one" value={vals[k] || ""} onChange={(e) => set(k, e.target.value)} autoComplete="off" />
    </label>);
  const text = (k: string, label: string, ph = "") => (
    <label className="block text-sm">{label}<Input className={inp} placeholder={ph} value={vals[k] || ""} onChange={(e) => set(k, e.target.value)} /></label>);
  const select = (k: string, label: string, what: string, extra: any = {}) => (
    <div className="text-sm">
      <div className="flex items-end gap-2">
        <div className="flex-1">{text(k, label)}</div>
        <Button size="sm" variant="outline" onClick={() => pick(what, extra)} disabled={busy}>List</Button>
      </div>
      {(lists[what] || []).length > 0 && (
        <NativeSelect className={inp + " mt-1"} value="" onChange={(e) => e.target.value && set(k, e.target.value)}>
          <option value="">Choose from {lists[what].length} found…</option>
          {lists[what].map((o) => <option key={o.key} value={o.key}>{o.name}{o.key !== o.name ? ` (${o.key})` : ""}</option>)}
        </NativeSelect>)}
    </div>);
  const mode = (k: string, opts: [string, string][]) => (
    <NativeSelect className={inp} value={vals[k] || ""} onChange={(e) => set(k, e.target.value)}>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</NativeSelect>);
  const actions = (sys: string, keys: string[]) => (
    <div className="mt-3 flex flex-wrap items-center gap-2">
      <Button variant="outline" onClick={() => test(sys)} disabled={busy}>Test connection</Button>
      <Button onClick={() => save(keys)} disabled={busy}>Save</Button>
      {msg[sys] && <span className={"text-sm " + (msg[sys].startsWith("OK") ? "text-green-700" : "text-red-700")}>{msg[sys]}</span>}
    </div>);

  if (!st) return <div><PageHeader title="Connections" /><ErrorNote error={err} />{!err && <Card><CardContent><SkeletonRows rows={6} /></CardContent></Card>}</div>;
  const cards = [
    { name: "Jira and Confluence", mode: "ATLASSIAN_MODE", keys: ["ATLASSIAN_SITE_URL", "ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN", "JIRA_PROJECT_KEY"], id: "jira" },
    { name: "TestRail", mode: "TESTRAIL_MODE", keys: ["TESTRAIL_URL", "TESTRAIL_USER", "TESTRAIL_API_KEY", "TESTRAIL_PROJECT"], id: "testrail" },
    { name: "GitHub", mode: "CI_MODE", keys: ["GITHUB_ACTIONS_TOKEN", "GITHUB_REPO"], id: "github" },
  ].map((c) => {
    const sys = st[c.id] || {};
    const live = vals[c.mode] && vals[c.mode] !== "mock";
    const have = c.keys.filter((k) => sys[k] && (sys[k].set || sys[k].value || vals[k])).length;
    return { ...c, live, have, pct: Math.round((have / c.keys.length) * 100) };
  });
  return (
    <div className="space-y-4">
      <PageHeader title="Connections" kicker="Choose the real systems QAForge reads from, and which projects, spaces and repositories it uses" />
      <ErrorNote error={err} />
      <div className="grid gap-3 sm:grid-cols-3">
        {cards.map((c) => (
          <div key={c.id} className="rounded-xl border border-border bg-card p-4">
            <div className="flex items-center justify-between"><span className="font-medium text-heading text-sm">{c.name}</span>
              <span className="flex items-center gap-1.5 text-xs text-muted-foreground"><span className={`h-2 w-2 rounded-full ${c.live && c.pct === 100 ? "bg-teal" : c.live ? "bg-amber" : "bg-border"}`} />{c.live ? (c.pct === 100 ? "Live" : "Needs details") : "Demo data"}</span></div>
            <Meter value={c.pct} tone={c.pct === 100 ? "ok" : "warn"} label="Setup progress" className="my-2.5" />
            <div className="text-xs text-muted-foreground">{c.have} of {c.keys.length} details filled in</div>
          </div>))}
      </div>
      {msg.saved && <div className="rounded bg-green-50 p-2 text-sm text-green-800">{msg.saved}</div>}
      <p className="text-sm text-muted-foreground">Tokens are stored only on the server and are never shown again. Everything stays in demo mode until you choose the real system.</p>

      <Card><CardHeader><CardTitle>Jira and Confluence</CardTitle></CardHeader><CardContent>
        <div className="grid gap-3 md:grid-cols-2">
          <label className="block text-sm">Mode{mode("ATLASSIAN_MODE", [["mock", "Demo data"], ["cloud", "Use real Jira / Confluence"]])}</label>
          {text("ATLASSIAN_SITE_URL", "Site URL", "https://yourteam.atlassian.net")}
          {text("ATLASSIAN_EMAIL", "Account email")}
          {secret("ATLASSIAN_API_TOKEN", "API token")}
          {select("JIRA_PROJECT_KEY", "Jira project", "jira_projects")}
          {select("CONFLUENCE_SPACE_KEY", "Confluence space", "confluence_spaces")}
        </div>
        {actions("jira", ["ATLASSIAN_MODE", "ATLASSIAN_SITE_URL", "ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN", "JIRA_PROJECT_KEY", "CONFLUENCE_SPACE_KEY"])}
      </CardContent></Card>

      <Card><CardHeader><CardTitle>TestRail</CardTitle></CardHeader><CardContent>
        <div className="grid gap-3 md:grid-cols-2">
          <label className="block text-sm">Mode{mode("TESTRAIL_MODE", [["mock", "Demo data"], ["real", "Use real TestRail"]])}</label>
          {text("TESTRAIL_URL", "TestRail URL", "https://yourteam.testrail.io")}
          {text("TESTRAIL_USER", "User email")}
          {secret("TESTRAIL_API_KEY", "API key")}
          {select("TESTRAIL_PROJECT", "TestRail project", "testrail_projects")}
        </div>
        {actions("testrail", ["TESTRAIL_MODE", "TESTRAIL_URL", "TESTRAIL_USER", "TESTRAIL_API_KEY", "TESTRAIL_PROJECT"])}
      </CardContent></Card>

      <Card><CardHeader><CardTitle>GitHub Actions (CI)</CardTitle></CardHeader><CardContent>
        <div className="grid gap-3 md:grid-cols-2">
          <label className="block text-sm">CI system{mode("CI_MODE", [["mock", "Demo data"], ["github", "GitHub Actions"], ["jenkins", "Jenkins"]])}</label>
          {secret("GITHUB_ACTIONS_TOKEN", "GitHub token (fine-grained: Contents, Workflows, Actions read/write)")}
          {select("GITHUB_REPO", "Repository", "github_repos")}
          {select("GITHUB_WORKFLOW", "Workflow file", "github_workflows", { repo: vals.GITHUB_REPO })}
          {select("GITHUB_BRANCH", "Branch", "github_branches", { repo: vals.GITHUB_REPO })}
        </div>
        <p className="mt-2 text-xs text-muted-foreground">Tip: enter the token, press List next to Repository, pick one, then list its workflows and branches.</p>
        {actions("github", ["CI_MODE", "GITHUB_ACTIONS_TOKEN", "GITHUB_REPO", "GITHUB_WORKFLOW", "GITHUB_BRANCH"])}
      </CardContent></Card>
    </div>
  );
}
