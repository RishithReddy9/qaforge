"use client";
// Who is testing this story and by when. It comes from Jira; a lead or admin can change it.
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { send } from "../../lib/api";
import { useMay } from "../../lib/auth";
import { useToast } from "../../lib/toast";
import { useLoad } from "../../lib/useLoad";

export function Assignee({ storyKey, value, onChanged }: { storyKey: string; value?: any; onChanged: () => void }) {
  const may = useMay("assigners");
  const { toast } = useToast();
  const { data: people } = useLoad<any[]>("/api/people");
  const assignee = value?.assignee || "";
  const due = value?.due || "";
  const save = async (next: { assignee: string; due: string }) => {
    try {
      await send(`/api/stories/${storyKey}/assignment`, next, "PUT");
      toast("Saved.", "success");
      onChanged();
    } catch (e: any) { toast(e.message, "error"); }
  };
  const name = people?.find((p) => p.username === assignee)?.name || assignee;
  return (
    <Card>
      <CardHeader><CardTitle>Who is testing this</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-sm">
        {may ? (
          <>
            <label className="block space-y-1">
              <span className="text-xs text-muted-foreground">Assigned to</span>
              <NativeSelect aria-label="Assigned to" value={assignee} onChange={(e) => save({ assignee: e.target.value, due })}>
                <option value="">Nobody yet</option>
                {people?.map((p) => <option key={p.username} value={p.username}>{p.name}</option>)}
              </NativeSelect>
            </label>
            <label className="block space-y-1">
              <span className="text-xs text-muted-foreground">Due</span>
              <Input type="date" aria-label="Due date" value={due} onChange={(e) => save({ assignee, due: e.target.value })} />
            </label>
          </>
        ) : <p>{name || "Nobody yet"}{due ? ` · due ${due}` : ""}</p>}
        {!assignee && value?.jira_name && <p className="text-xs text-amber">Jira has {value.jira_name}, but no QAForge user here has that email address.</p>}
      </CardContent>
    </Card>
  );
}
