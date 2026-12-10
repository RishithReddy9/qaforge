"use client";
// The rules in force, read from policy.yaml: who may approve what, what always needs a person, sign-in and retention.
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { send } from "../../lib/api";
import { useMay } from "../../lib/auth";
import { useToast } from "../../lib/toast";

const Roles = ({ roles }: { roles: string[] }) => <span className="inline-flex flex-wrap gap-1">{roles.map((r) => <Badge key={r} variant={r === "admin" ? "navy" : r === "lead" ? "indigo" : "gray"}>{r}</Badge>)}</span>;

function Pairs({ title, rows, action }: { title: string; rows: string[][]; action?: React.ReactNode }) {
  return (
    <Card><CardHeader><CardTitle>{title}</CardTitle>{action && <CardAction>{action}</CardAction>}</CardHeader><CardContent>
      <dl className="divide-y divide-border text-sm">
        {rows.map(([k, v]) => <div key={k} className="flex flex-wrap justify-between gap-x-4 py-2 first:pt-0"><dt className="text-muted-foreground first-letter:uppercase">{k}</dt><dd className="font-medium">{v}</dd></div>)}
      </dl>
    </CardContent></Card>
  );
}

export function Controls({ c }: { c: any }) {
  const admin = useMay("admin_actions");
  const { toast } = useToast();
  const [preview, setPreview] = useState<string>("");
  const dryRun = async () => {
    try { setPreview(JSON.stringify(await send("/api/governance/retention/run", { dry_run: true }), null, 2)); } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <div className="space-y-5">
      <p className="text-sm text-muted-foreground">
        Policy version {c.policy.version}, owned by {c.policy.owner}. Roles are <b className={c.enforced ? "text-teal" : "text-rose"}>{c.enforced ? "enforced" : "not enforced"}</b>.
        To change a rule, edit <span className="font-mono">policy.yaml</span>; the edit then waits under Changes until it is approved.
      </p>
      <Card><CardHeader><CardTitle>What needs a person, and who</CardTitle></CardHeader><CardContent>
        <Table><TableHeader><TableRow><TableHead>Action</TableHead><TableHead>Who may approve</TableHead><TableHead>Second person</TableHead></TableRow></TableHeader><TableBody>
          {c.gates.map((g: any) => (
            <TableRow key={g.gate}><TableCell data-label="Action" className="whitespace-normal text-sm font-semibold">{g.label}</TableCell>
              <TableCell data-label="Who may approve"><Roles roles={g.roles} /></TableCell>
              <TableCell data-label="Second person">{g.second_person ? <Badge variant="teal">required</Badge> : <span className="text-xs text-muted-foreground">no</span>}</TableCell></TableRow>
          ))}
          {c.permissions.map((p: any) => (
            <TableRow key={p.label}><TableCell data-label="Action" className="whitespace-normal text-sm font-semibold">{p.label}</TableCell>
              <TableCell data-label="Who may approve"><Roles roles={p.roles} /></TableCell><TableCell data-label="Second person"><span className="text-xs text-muted-foreground">no</span></TableCell></TableRow>
          ))}
        </TableBody></Table>
      </CardContent></Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card><CardHeader><CardTitle>Writes to outside systems</CardTitle></CardHeader><CardContent>
          <p className="mb-2 text-sm text-muted-foreground">These tools refuse to run without a recorded human approval.</p>
          <ul className="flex flex-wrap gap-1.5">{c.write_tools.map((t: string) => <li key={t} className="rounded-md border bg-muted px-2 py-1 font-mono text-xs">{t}</li>)}</ul>
        </CardContent></Card>
        <Card><CardHeader><CardTitle>Agent autonomy</CardTitle></CardHeader><CardContent>
          <p className="mb-2 text-sm text-muted-foreground">L1 suggests · L2 acts after approval · L3 acts alone on reversible actions.</p>
          <ul className="flex flex-wrap gap-1.5">{c.agents.map((a: any) => <li key={a.agent}><Badge variant={a.autonomy === "L3" ? "amber" : "gray"}>{a.agent.replace(/_/g, " ")} · {a.autonomy}</Badge></li>)}</ul>
        </CardContent></Card>
        <Pairs title="Sign-in rules" rows={c.sign_in} />
        <Pairs title="Data retention" rows={c.retention} action={admin ? <Button size="sm" variant="outline" onClick={dryRun}>Preview next purge</Button> : undefined} />
      </div>
      {preview && <Card><CardHeader><CardTitle>What the next purge would delete (nothing was deleted)</CardTitle></CardHeader><CardContent><pre className="overflow-auto rounded-lg border bg-muted p-3 font-mono text-xs">{preview}</pre></CardContent></Card>}
    </div>
  );
}
