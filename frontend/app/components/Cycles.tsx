"use client";
// Test cycles: the cases run for one release, who runs each, what happened, and the lead's sign-off.
import { ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { fmtDate, send } from "../lib/api";
import { useMay } from "../lib/auth";
import { useToast } from "../lib/toast";
import { useLoad } from "../lib/useLoad";
import { usePoll } from "../lib/usePoll";
import { Empty, ErrorNote, SkeletonRows } from "./qf";

const TONE: Record<string, "teal" | "rose" | "amber" | "gray"> = { passed: "teal", failed: "rose", blocked: "amber", not_run: "gray" };

function Cycle({ c, people, open, toggle, reload }: { c: any; people: any[]; open: boolean; toggle: () => void; reload: () => void }) {
  const { toast } = useToast();
  const maySign = useMay("release_approvers");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [sign, setSign] = useState("");
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try { await fn(); toast(done, "success"); reload(); } catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };
  const record = (id: string, status: string) => {
    if (status !== "passed" && (notes[id] || "").trim().length < 5) { toast("Write what happened first: a failed or blocked result needs a note.", "error"); return; }
    act(() => send(`/api/cycles/${c.id}/results`, { case_ids: [id], status, notes: notes[id] || "" }), "Result saved.");
  };
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4">
        <button type="button" className="flex min-w-0 flex-1 basis-64 items-center gap-3 text-left" aria-expanded={open} onClick={toggle}>
          <ChevronRight className={cn("size-4 shrink-0 transition-transform", open && "rotate-90")} aria-hidden />
          <span className="min-w-0">
            <span className="block font-mono text-[11px] text-muted-foreground">{c.release ? `Release ${c.release}` : "No release named"} · started {fmtDate(c.created_at)}</span>
            <span className="block font-display text-lg font-extrabold leading-snug text-heading">{c.name}</span>
          </span>
        </button>
        <div className="flex flex-wrap items-center gap-1.5">
          {Object.entries(c.counts as Record<string, number>).filter(([, n]) => n > 0).map(([k, n]) => <Badge key={k} variant={TONE[k]}>{n} {k.replace("_", " ")}</Badge>)}
          {c.signed_at ? <Badge variant="navy">signed off by {c.signed_by}</Badge> : <Badge variant="gray">not signed off</Badge>}
        </div>
      </div>
      {open && (
        <CardContent className="space-y-4">
          <Table>
            <TableHeader><TableRow><TableHead>Case</TableHead><TableHead>Title</TableHead><TableHead>Assigned to</TableHead><TableHead>Result</TableHead><TableHead>Record</TableHead></TableRow></TableHeader>
            <TableBody>
              {c.cases.map((x: any) => (
                <TableRow key={x.case_id} className="align-top">
                  <TableCell data-label="Case" className="font-mono text-xs">{x.id}</TableCell>
                  <TableCell data-label="Title" className="max-w-sm whitespace-normal text-sm">
                    <details>
                      <summary className="cursor-pointer text-heading">{x.title}</summary>
                      <ol className="mt-1 list-decimal pl-5 text-xs">{x.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
                      <div className="text-xs"><b>Expected:</b> {x.expected}</div>
                    </details>
                  </TableCell>
                  <TableCell data-label="Assigned to">
                    {c.signed_at ? <span className="text-xs">{x.assignee || "nobody"}</span> : (
                      <NativeSelect size="sm" aria-label={`Who runs ${x.id}`} value={x.assignee} disabled={busy}
                        onChange={(e) => act(() => send(`/api/cycles/${c.id}/assign`, { case_ids: [x.case_id], assignee: e.target.value }, "PUT"), "Saved.")}>
                        <option value="">Nobody</option>
                        {people.map((p) => <option key={p.username} value={p.username}>{p.name}</option>)}
                      </NativeSelect>
                    )}
                  </TableCell>
                  <TableCell data-label="Result" className="whitespace-normal">
                    <Badge variant={TONE[x.result]}>{x.result.replace("_", " ")}</Badge>
                    {x.by && <div className="mt-1 text-[11px] text-muted-foreground">{x.by}{x.notes ? `: ${x.notes.slice(0, 120)}` : ""}</div>}
                  </TableCell>
                  <TableCell data-label="Record" className="whitespace-normal">
                    {!c.signed_at && (
                      <div className="flex max-w-xs flex-col gap-1">
                        <Input aria-label={`Note for ${x.id}`} placeholder="Note" value={notes[x.case_id] || ""} onChange={(e) => setNotes({ ...notes, [x.case_id]: e.target.value })} />
                        <div className="flex gap-1">
                          <Button size="sm" disabled={busy} onClick={() => record(x.case_id, "passed")}>Passed</Button>
                          <Button size="sm" variant="danger" disabled={busy} onClick={() => record(x.case_id, "failed")}>Failed</Button>
                          <Button size="sm" variant="outline" disabled={busy} onClick={() => record(x.case_id, "blocked")}>Blocked</Button>
                        </div>
                      </div>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {c.signed_at ? (
            <p className="text-sm">Signed off by <b>{c.signed_by}</b> on {fmtDate(c.signed_at)}.{c.sign_note ? ` “${c.sign_note}”` : ""}</p>
          ) : maySign ? (
            <div className="space-y-2 rounded-lg border p-3">
              <div className="text-sm font-semibold text-heading">Sign off this cycle</div>
              <Textarea aria-label="Sign-off note" rows={2} value={sign} onChange={(e) => setSign(e.target.value)}
                placeholder={c.counts.passed === c.total ? "Note (optional)" : "Say why it is acceptable that not everything passed"} />
              <Button disabled={busy} onClick={() => act(() => send(`/api/cycles/${c.id}/signoff`, { note: sign }), "Signed off.")}>Sign off</Button>
            </div>
          ) : <p className="text-sm text-muted-foreground">A lead or admin signs off when the testing is finished.</p>}
        </CardContent>
      )}
    </Card>
  );
}

export function Cycles() {
  const { data, error, reload } = usePoll<any[]>("/api/cycles", 10000, () => true);
  const { data: people } = useLoad<any[]>("/api/people");
  const [open, setOpen] = useState("");
  useEffect(() => { setOpen(new URLSearchParams(window.location.search).get("cycle") || ""); }, []);
  return (
    <div className="space-y-4">
      <ErrorNote error={error} />
      {!data ? !error && <SkeletonRows rows={4} /> : !data.length ? (
        <Card><CardContent><Empty>No test cycle yet. On the Library tab, tick the cases for a release and choose “Start a test cycle”.</Empty></CardContent></Card>
      ) : data.map((c) => <Cycle key={c.id} c={c} people={people || []} open={open === c.id} toggle={() => setOpen(open === c.id ? "" : c.id)} reload={reload} />)}
    </div>
  );
}
