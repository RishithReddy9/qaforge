"use client";
// Step 1: system-level credentials. Which project or repository to use is chosen per workspace in step 2.
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { cn } from "@/lib/utils";
import { SkeletonRows } from "../components/qf";
import { get, send } from "../lib/api";
import { useToast } from "../lib/toast";

type Field = [key: string, label: string, kind: "text" | "secret", placeholder?: string];
const SYSTEMS: { id: string; name: string; mode: string; options: [string, string][]; fields: Field[] }[] = [
  { id: "jira", name: "Jira and Confluence", mode: "ATLASSIAN_MODE", options: [["mock", "Demo data"], ["cloud", "Use real Jira / Confluence"]],
    fields: [["ATLASSIAN_SITE_URL", "Site URL", "text", "https://yourteam.atlassian.net"], ["ATLASSIAN_EMAIL", "Account email", "text"], ["ATLASSIAN_API_TOKEN", "API token", "secret"]] },
  { id: "github", name: "GitHub (code and CI)", mode: "CI_MODE", options: [["mock", "Demo data"], ["github", "GitHub Actions"], ["jenkins", "Jenkins"]],
    fields: [["GITHUB_ACTIONS_TOKEN", "GitHub token (fine-grained: Contents, Pull requests and Actions read/write)", "secret"]] },
];

export function ConnectStep({ onSaved }: { onSaved: () => void }) {
  const { toast } = useToast();
  const [status, setStatus] = useState<any>(null);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<Record<string, { ok: boolean; text: string }>>({});
  const [busy, setBusy] = useState("");

  const load = () => get("/api/connections").then((s) => {
    setStatus(s);
    const v: Record<string, string> = {};
    Object.values<any>(s).forEach((sys) => Object.entries<any>(sys).forEach(([k, r]) => { if (r.kind !== "secret") v[k] = r.value || ""; }));
    setVals(v);
  }).catch((e) => toast(e.message, "error"));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (id: string, fn: () => Promise<void>) => {
    setBusy(id);
    try { await fn(); } catch (e: any) { toast(e.message, "error"); }
    setBusy("");
  };
  const test = (id: string) => act(id, async () => {
    const r = await send(`/api/connections/test/${id}`, { values: vals });
    setMsg((m) => ({ ...m, [id]: { ok: r.ok, text: r.detail } }));
  });
  const save = (sys: (typeof SYSTEMS)[number]) => act(sys.id, async () => {
    const values: Record<string, string> = {};
    [sys.mode, ...sys.fields.map((f) => f[0])].forEach((k) => { if (vals[k] !== undefined) values[k] = vals[k]; });
    await send("/api/connections", { values }, "PUT");
    await load();
    toast(`${sys.name} saved and applied.`, "success");
    onSaved();
  });

  if (!status) return <SkeletonRows rows={6} />;
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">Credentials apply to the whole installation. They are stored only on the server and never shown again. A system left on demo data uses the built-in simulator.</p>
      {SYSTEMS.map((sys) => {
        const live = vals[sys.mode] && vals[sys.mode] !== "mock";
        const testable = sys.id !== "github" || vals[sys.mode] !== "jenkins";
        return (
          <Card key={sys.id}>
            <CardHeader>
              <CardTitle>{sys.name}</CardTitle>
              <CardAction><Badge variant={live ? "teal" : "gray"}>{live ? "live" : "demo data"}</Badge></CardAction>
            </CardHeader>
            <CardContent>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor={sys.mode}>Mode</Label>
                  <NativeSelect id={sys.mode} className="w-full" value={vals[sys.mode] || "mock"} onChange={(e) => setVals((v) => ({ ...v, [sys.mode]: e.target.value }))}>
                    {sys.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </NativeSelect>
                </div>
                {sys.fields.map(([k, label, kind, ph]) => (
                  <div key={k} className="space-y-1.5">
                    <Label htmlFor={k}>{label} {kind === "secret" && status[sys.id]?.[k]?.set && <Badge variant="teal">saved</Badge>}</Label>
                    <Input id={k} type={kind === "secret" ? "password" : "text"} autoComplete="off" placeholder={kind === "secret" ? "leave blank to keep the saved one" : ph}
                      value={vals[k] || ""} onChange={(e) => setVals((v) => ({ ...v, [k]: e.target.value }))} />
                  </div>
                ))}
              </div>
              {vals[sys.mode] === "jenkins" && <p className="mt-2 text-xs text-muted-foreground">Jenkins is configured in <code>.env</code> (JENKINS_URL, JENKINS_USER, JENKINS_API_TOKEN).</p>}
              <div className="mt-4 flex flex-wrap items-center gap-2">
                {testable && <Button variant="outline" disabled={!!busy} onClick={() => test(sys.id)}>{busy === sys.id ? "Working…" : "Test connection"}</Button>}
                <Button disabled={!!busy} onClick={() => save(sys)}>Save</Button>
                {msg[sys.id] && <span role="status" className={cn("text-sm", msg[sys.id].ok ? "text-teal" : "text-rose")}>{msg[sys.id].ok ? "Connected: " : "Problem: "}{msg[sys.id].text}</span>}
              </div>
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
