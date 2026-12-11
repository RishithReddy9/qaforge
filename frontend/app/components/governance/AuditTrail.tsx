"use client";
// The tamper-evident audit log: search it, check it has not been altered, seal it, export it.
import { Download } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { API, fmtDate, send } from "../../lib/api";
import { useMay } from "../../lib/auth";
import { useToast } from "../../lib/toast";
import { useLoad } from "../../lib/useLoad";
import { Empty, ErrorNote, SkeletonRows } from "../qf";

export function AuditTrail() {
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [days, setDays] = useState(30);
  const query = `search=${encodeURIComponent(search)}&days=${days}`;
  const admin = useMay("admin_actions");
  const events = useLoad<any[]>(`/api/governance/audit/events?${query}`, [query, admin]);
  const chain = useLoad<any>("/api/governance/audit/verify");
  const { toast } = useToast();
  useEffect(() => { const t = setTimeout(() => setSearch(typed.trim()), 300); return () => clearTimeout(t); }, [typed]);
  const seal = async () => {
    try { await send("/api/governance/audit/seal"); toast("Audit log sealed.", "success"); chain.load(); events.load(); } catch (e: any) { toast(e.message, "error"); }
  };
  const v = chain.data;
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader><CardTitle>Integrity</CardTitle>{admin && <CardAction><Button size="sm" variant="outline" onClick={seal}>Seal now</Button></CardAction>}</CardHeader>
        <CardContent>
          {!v ? <SkeletonRows rows={1} /> : (
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <Badge variant={v.ok ? "teal" : "rose"}>{v.ok ? "intact" : "TAMPERED"}</Badge>
              <span className="text-muted-foreground">{v.events} events · {v.seals} seals · {v.unsealed_events} not yet sealed</span>
            </div>
          )}
          {v && !v.ok && <ul className="mt-2 text-sm text-rose">{v.problems.map((p: string) => <li key={p}>{p}</li>)}</ul>}
        </CardContent>
      </Card>
      {!admin ? <Card><CardContent><p className="text-sm text-muted-foreground">Only an admin can read the entries. Anyone can see above that the log has not been altered.</p></CardContent></Card> : <Card>
        <CardHeader><CardTitle>Who did what, and when</CardTitle></CardHeader>
        <CardContent>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <Input aria-label="Search the audit log" className="min-w-44 flex-1" placeholder="Search person, action or target" value={typed} onChange={(e) => setTyped(e.target.value)} />
            <NativeSelect size="sm" aria-label="Period" value={String(days)} onChange={(e) => setDays(Number(e.target.value))}>
              <option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="365">Last year</option>
            </NativeSelect>
            {<a className={cn(buttonVariants({ variant: "outline", size: "sm" }), "gap-1.5")} href={`${API}/api/governance/audit/export.csv?${query}`}><Download className="size-4" aria-hidden />Export CSV</a>}
          </div>
          <ErrorNote error={events.error} />
          {!events.data ? <SkeletonRows /> : !events.data.length ? <Empty>No event matches.</Empty> : (
            <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>Who</TableHead><TableHead>Action</TableHead><TableHead>Target</TableHead><TableHead>Details</TableHead></TableRow></TableHeader><TableBody>
              {events.data.map((a) => (
                <TableRow key={a.id} className="align-top">
                  <TableCell data-label="When" className="text-xs text-muted-foreground">{fmtDate(a.ts)}</TableCell>
                  <TableCell data-label="Who" className="text-xs">{a.actor}</TableCell>
                  <TableCell data-label="Action" className="text-xs font-semibold">{a.action.replace(/_/g, " ")}</TableCell>
                  <TableCell data-label="Target" className="max-w-56 whitespace-normal break-all font-mono text-xs">{a.target}</TableCell>
                  <TableCell data-label="Details" className="max-w-96 whitespace-normal break-all font-mono text-[11px] text-muted-foreground">{JSON.stringify(a.details).slice(0, 220)}</TableCell>
                </TableRow>
              ))}
            </TableBody></Table>
          )}
          {events.data?.length === 200 && <p className="mt-2 text-xs text-muted-foreground">Showing the newest 200. Narrow the search, or export for the full list.</p>}
        </CardContent>
      </Card>}
    </div>
  );
}
