"use client";
// One path per story with the next step, who has it, what the product owner replied and which code is being read.
import { useState } from "react";
import { Check } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { fmtDate, send } from "../lib/api";
import { useMay } from "../lib/auth";
import { useToast } from "../lib/toast";
import { usePoll } from "../lib/usePoll";

const STEPS = [
  ["questions", "Questions", "Generate test cases, then answer any questions about the story."],
  ["cases", "Cases", "Test cases are being written."],
  ["review", "Review", "Approve, edit or reject each test case."],
  ["automate", "Automate", "Choose which cases to automate, or record manual results."],
  ["results", "Results", "Record results and look at any failures."],
] as const;

export function StoryPath({ storyKey }: { storyKey: string }) {
  const { toast } = useToast();
  const lead = useMay("release_approvers");
  const base = `/api/work/stories/${storyKey}`;
  const { data: st, reload } = usePoll<any>(`${base}/status`, 6000, () => true);
  const { data: replies, reload: reloadReplies } = usePoll<any[]>(`${base}/po-replies`, 20000, () => true);
  const { data: code, reload: reloadCode } = usePoll<any>(`${base}/code`, 20000, () => true);
  const [assignee, setAssignee] = useState<string | null>(null);
  const [due, setDue] = useState<string | null>(null);
  const at = Math.max(0, STEPS.findIndex((s) => s[0] === st?.step));

  const act = async (fn: () => Promise<unknown>, done: string, after?: () => void) => {
    try { await fn(); toast(done, "success"); after?.(); } catch (e: any) { toast(e.message, "error"); }
  };

  return (
    <div className="mb-5 space-y-4">
      {st && (
        <Card><CardContent className="space-y-3 pt-4">
          <ol className="flex flex-wrap gap-2">
            {STEPS.map(([id, label], i) => (
              <li key={id} aria-current={i === at ? "step" : undefined}
                className={cn("flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm", i === at ? "border-ember bg-muted font-extrabold text-heading" : "text-muted-foreground")}>
                {i < at ? <Check className="size-3.5 text-teal" aria-hidden /> : <span className="font-mono text-xs">{i + 1}</span>}{label}
              </li>
            ))}
          </ol>
          <p className="text-sm"><b className="text-heading">Next:</b> {STEPS[at][2]}</p>
          {st.changed && <div role="alert" className="rounded-lg border border-amber/40 bg-amber-soft px-3 py-2 text-sm text-amber">The story or its code changed. Check that the test cases still match.</div>}
          {lead ? (
            <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); act(() => send(`/api/work/assignments/${storyKey}`, { assignee: assignee ?? st.assignee ?? "", due_date: (due ?? st.due_date) || null }, "PUT"), "Assignment saved.", reload); }}>
              <div className="space-y-1"><Label htmlFor="assignee">Assigned to</Label><Input id="assignee" className="w-48" value={assignee ?? st.assignee ?? ""} onChange={(e) => setAssignee(e.target.value)} /></div>
              <div className="space-y-1"><Label htmlFor="due">Due</Label><Input id="due" type="date" className="w-40" value={due ?? st.due_date ?? ""} onChange={(e) => setDue(e.target.value)} /></div>
              <Button type="submit" variant="outline" size="sm">Save</Button>
            </form>
          ) : (st.assignee || st.due_date) && <p className="text-xs text-muted-foreground">Assigned to {st.assignee || "nobody"}{st.due_date ? ` · due ${st.due_date}` : ""}</p>}
        </CardContent></Card>
      )}

      {!!replies?.length && (
        <Card><CardHeader><CardTitle>Replies from Jira, waiting for your check</CardTitle></CardHeader><CardContent>
          <ul className="space-y-2 text-sm">
            {replies.map((r) => (
              <li key={r.id} className="flex flex-wrap items-start justify-between gap-2 rounded-lg bg-muted px-3 py-2">
                <div className="min-w-0 flex-1"><b>{r.author}</b> <span className="text-xs text-muted-foreground">{fmtDate(r.ts)}</span><div className="mt-1 whitespace-pre-wrap">{r.text}</div></div>
                <Button size="sm" onClick={() => act(() => send(`${base}/po-replies/${r.id}/confirm`), "Reply will be used.", reloadReplies)}>Use this answer</Button>
              </li>
            ))}
          </ul>
        </CardContent></Card>
      )}

      {code && (
        <Card><CardHeader><CardTitle>New code for this story</CardTitle></CardHeader><CardContent className="text-sm">
          {code.chosen ? <p>Reading <b>{code.chosen.number ? `pull request #${code.chosen.number}` : code.chosen.ref}</b> at commit <span className="font-mono text-xs">{String(code.chosen.sha || "").slice(0, 10)}</span>.</p>
            : !code.candidates?.length ? <p className="text-muted-foreground">New code not available. Story and code are not compared.</p> : <p>Pick the pull request or branch for this story:</p>}
          {code.status !== "confirmed" && !!code.candidates?.length && (
            <ul className="mt-2 space-y-1.5">
              {code.candidates.map((c: any) => (
                <li key={c.ref} className="flex flex-wrap items-center justify-between gap-2">
                  <span>{c.number ? <Badge variant="indigo">#{c.number}</Badge> : null} {c.title || c.ref}</span>
                  <Button size="sm" variant="outline" onClick={() => act(() => send(`${base}/code`, { ref: c.ref }), "Code selected.", reloadCode)}>Use this</Button>
                </li>
              ))}
            </ul>
          )}
        </CardContent></Card>
      )}
    </div>
  );
}
