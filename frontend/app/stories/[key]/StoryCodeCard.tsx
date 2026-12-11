"use client";
// Which pull request or branch implements this story. QAForge reads it for this story only and never runs it.
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { send } from "../../lib/api";
import { useToast } from "../../lib/toast";
import { useLoad } from "../../lib/useLoad";

export function StoryCodeCard({ storyKey }: { storyKey: string }) {
  const { toast } = useToast();
  const { data, error } = useLoad<any>(`/api/stories/${storyKey}/code`);
  const [saved, setSaved] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const view = saved || data;
  const choose = async (commit: string) => {
    setBusy(true);
    try { setSaved(await send(`/api/stories/${storyKey}/code`, { commit }, "PUT")); }
    catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };
  const picked = view?.chosen?.kind && view.chosen.kind !== "none" ? view.chosen : null;
  return (
    <Card className="mb-5">
      <CardHeader><CardTitle>New code for this story</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-sm">
        {error ? <p className="text-rose">{error}</p> : !view ? <p className="text-muted-foreground">Looking for a pull request or branch…</p> : (
          <>
            <p><b className="text-heading">{view.status}.</b>{" "}
              <span className="text-muted-foreground">{picked ? "Test cases are written with this code in view." : "The story is not compared with code until you pick one."}</span></p>
            {view.error && <p className="text-rose">The search did not work: {view.error}</p>}
            {view.changes.length === 0 && !view.error && <p className="text-muted-foreground">No open pull request or branch has {storyKey} in its name.</p>}
            {view.changes.length > 0 && (
              <ul className="space-y-1.5">
                {view.changes.map((c: any) => {
                  const current = picked?.ref === c.ref && (picked.number || 0) === (c.number || 0);
                  return (
                    <li key={`${c.number}-${c.ref}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2">
                      <span className="min-w-0 wrap-anywhere">
                        {c.number ? <>Pull request #{c.number}: {c.title}</> : <>Branch</>} <code className="text-xs">{c.ref}</code> <span className="text-xs text-muted-foreground">{c.commit.slice(0, 7)}</span>
                      </span>
                      {current ? <Badge variant="teal">using this</Badge> : <Button size="sm" variant="outline" disabled={busy} onClick={() => choose(c.commit)}>Use this</Button>}
                    </li>
                  );
                })}
              </ul>
            )}
            {view.chosen?.kind !== "none" && <Button size="sm" variant="ghost" disabled={busy} onClick={() => choose("")}>There is no new code for this story</Button>}
          </>
        )}
      </CardContent>
    </Card>
  );
}
