"use client";
// Test cycles: a named set of cases for a release, who runs each, results, and the lead's sign-off.
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { Empty, ErrorNote, PageHeader, Stat } from "../components/qf";
import { fmtDate, get, send } from "../lib/api";
import { useMay } from "../lib/auth";
import { useToast } from "../lib/toast";
import { useLoad } from "../lib/useLoad";

export default function Cycles() {
  const { data: cycles, error, load } = useLoad<any[]>("/api/cycles");
  const { data: library } = useLoad<any>("/api/tests");
  const lead = useMay("release_approvers");
  const { toast } = useToast();
  const [sel, setSel] = useState<any>(null);
  const [name, setName] = useState("");
  const [release, setRelease] = useState("");
  const [who, setWho] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [offer, setOffer] = useState<Record<string, boolean>>({});
  const [signNote, setSignNote] = useState("");
  const cases: any[] = library?.cases || [];

  const act = async (fn: () => Promise<unknown>) => { try { await fn(); } catch (e: any) { toast(e.message, "error"); } };
  const open = (id: string) => act(async () => setSel(await get(`/api/cycles/${id}`)));
  const create = () => act(async () => {
    await send("/api/cycles", { name, release, cases: picked.map((case_id) => ({ case_id, assignee: who })) });
    setName(""); setPicked([]); await load(); toast("Test cycle created.", "success");
  });
  const record = (case_id: string, result: string) => act(async () => {
    const r = await send(`/api/cycles/${sel.id}/results`, { case_id, result, note: notes[case_id] || "" });
    if (r.bug_draft_offered) setOffer((o) => ({ ...o, [case_id]: true }));
    await open(sel.id); await load();
  });
  const draft = (case_id: string) => act(async () => {
    await send(`/api/cycles/${sel.id}/bug-draft`, { case_id });
    setOffer((o) => ({ ...o, [case_id]: false })); toast("Bug drafted. It needs approval before it is filed in Jira.", "success");
  });
  const signOff = () => act(async () => { await send(`/api/cycles/${sel.id}/signoff`, { note: signNote }); setSignNote(""); await open(sel.id); await load(); toast("Signed off.", "success"); });

  const releases = [...new Set((cycles || []).map((c) => c.release).filter(Boolean))] as string[];
  const sum = (rel: string, key: string) => (cycles || []).filter((c) => c.release === rel).reduce((n, c) => n + (c[key] || 0), 0);

  return (
    <div className="space-y-5">
      <PageHeader eyebrow="Work · Impact analyzer" title="Test cycles" kicker="What was run for each release, and who signed it off">
        <Link href="/release-gate" className="text-sm font-semibold text-primary underline">Back to impact analyzer</Link>
      </PageHeader>
      <ErrorNote error={error} />

      {releases.length > 0 && (
        <Card><CardHeader><CardTitle>By release</CardTitle></CardHeader><CardContent className="space-y-3">
          {releases.map((r) => (
            <div key={r} className="flex flex-wrap items-center gap-3">
              <b className="w-28 text-heading">{r}</b>
              <Stat label="Cases" value={sum(r, "total")} /><Stat label="Passed" value={sum(r, "passed")} tone="teal" />
              <Stat label="Failed" value={sum(r, "failed")} tone={sum(r, "failed") ? "rose" : "teal"} />
              <Stat label="Not run or blocked" value={sum(r, "total") - sum(r, "passed") - sum(r, "failed")} />
            </div>
          ))}
        </CardContent></Card>
      )}

      <Card><CardHeader><CardTitle>Cycles</CardTitle></CardHeader><CardContent>
        {!cycles?.length ? <Empty>No test cycles yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Name</TableHead><TableHead>Release</TableHead><TableHead>Passed</TableHead><TableHead>Status</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {cycles.map((c) => (
              <TableRow key={c.id}>
                <TableCell data-label="Name" className="font-semibold">{c.name}</TableCell>
                <TableCell data-label="Release">{c.release}</TableCell>
                <TableCell data-label="Passed">{c.passed}/{c.total}</TableCell>
                <TableCell data-label="Status"><Badge>{c.status}</Badge></TableCell>
                <TableCell className="text-right"><Button size="sm" variant="outline" onClick={() => open(c.id)}>Open</Button></TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>

      {sel && (
        <Card><CardHeader><CardTitle>{`${sel.name} · ${sel.release}`}</CardTitle></CardHeader><CardContent className="space-y-3">
          {sel.evidence?.summary && <p className="text-sm text-muted-foreground">{sel.evidence.summary}</p>}
          <ul className="divide-y divide-border">
            {sel.cases?.map((c: any) => (
              <li key={c.case_id} className="space-y-2 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <span><b className="text-heading">{c.title}</b> <span className="text-xs text-muted-foreground">{c.assignee || "unassigned"}</span></span>
                  <Badge variant={c.result === "passed" ? "teal" : c.result === "failed" ? "rose" : "gray"}>{c.result || "not run"}</Badge>
                </div>
                {!sel.signoff && (
                  <div className="flex flex-wrap items-center gap-2">
                    <Input className="min-w-48 flex-1" aria-label={`Note for ${c.title}`} placeholder="Note (what happened)" value={notes[c.case_id] || ""} onChange={(e) => setNotes({ ...notes, [c.case_id]: e.target.value })} />
                    <Button size="sm" variant="outline" onClick={() => record(c.case_id, "passed")}>Passed</Button>
                    <Button size="sm" variant="danger" onClick={() => record(c.case_id, "failed")}>Failed</Button>
                    <Button size="sm" variant="outline" onClick={() => record(c.case_id, "blocked")}>Blocked</Button>
                    {offer[c.case_id] && <Button size="sm" onClick={() => draft(c.case_id)}>Draft a bug</Button>}
                  </div>
                )}
              </li>
            ))}
          </ul>
          {sel.signoff ? <p className="text-sm font-semibold text-teal">Signed off by {sel.signoff.by} on {fmtDate(sel.signoff.ts)}. {sel.signoff.note}</p> : lead && (
            <div className="space-y-2 border-t pt-3">
              <Label htmlFor="sign-note">Sign-off note</Label>
              <Textarea id="sign-note" rows={2} value={signNote} onChange={(e) => setSignNote(e.target.value)} />
              <Button onClick={signOff}>Sign off this cycle</Button>
            </div>
          )}
        </CardContent></Card>
      )}

      <Card><CardHeader><CardTitle>New test cycle</CardTitle></CardHeader><CardContent className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="space-y-1"><Label htmlFor="c-name">Name</Label><Input id="c-name" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <div className="space-y-1"><Label htmlFor="c-release">Release</Label><Input id="c-release" value={release} onChange={(e) => setRelease(e.target.value)} /></div>
          <div className="space-y-1"><Label htmlFor="c-who">Assign to</Label><Input id="c-who" value={who} onChange={(e) => setWho(e.target.value)} placeholder="username" /></div>
        </div>
        {!cases.length ? <Empty>No published test cases yet.</Empty> : (
          <>
            <NativeSelect aria-label="Select cases" value="" onChange={(e) => setPicked(e.target.value === "all" ? cases.map((c) => c.case_id) : [])}>
              <option value="">{picked.length} selected…</option><option value="all">Select all</option><option value="none">Select none</option>
            </NativeSelect>
            <ul className="max-h-64 space-y-1.5 overflow-auto">
              {cases.map((c) => (
                <li key={c.case_id}><label className="flex items-start gap-2 text-sm">
                  <Checkbox checked={picked.includes(c.case_id)} onCheckedChange={(v) => setPicked((p) => (v ? [...p, c.case_id] : p.filter((x) => x !== c.case_id)))} />
                  <span>{c.title}</span>
                </label></li>
              ))}
            </ul>
          </>
        )}
        <Button disabled={!name.trim() || !release.trim() || !picked.length} onClick={create}>Create cycle</Button>
      </CardContent></Card>
    </div>
  );
}
