"use client";
// Step 3: who can see each workspace. Admins always can.
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Empty } from "../components/qf";
import { get, send } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useToast } from "../lib/toast";

export function MembersStep({ workspaces, selected, onSaved }: { workspaces: { key: string; name: string }[]; selected: string; onSaved: () => void }) {
  const { me } = useAuth();
  const { toast } = useToast();
  const [key, setKey] = useState(selected);
  const [users, setUsers] = useState<any[]>([]);
  const [members, setMembers] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const current = workspaces.some((workspace) => workspace.key === key) ? key : "";
  const [loadedKey, setLoadedKey] = useState("");

  useEffect(() => { if (selected) setKey(selected); }, [selected]);
  useEffect(() => { if (me?.auth_enabled) get("/api/auth/users").then((r) => setUsers(r.users)).catch((e) => toast(e.message, "error")); }, [me?.auth_enabled]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    setLoadedKey("");
    if (!current) return;
    let currentRequest = true;
    get(`/api/workspaces/${current}`).then((w) => {
      if (!currentRequest) return;
      setMembers(w.members);
      setLoadedKey(current);
    }).catch((e) => { if (currentRequest) toast(e.message, "error"); });
    return () => { currentRequest = false; };
  }, [current, toast]);

  const save = async () => {
    setBusy(true);
    try {
      await send(`/api/workspaces/${current}/members`, { members }, "PUT");
      toast(`Members of ${current} saved.`, "success");
      onSaved();
    } catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };

  if (me && !me.auth_enabled) return <Card><CardContent><Empty>Sign-in is off (QAFORGE_AUTH=off), so everyone sees every workspace.</Empty></CardContent></Card>;
  if (!workspaces.length) return <Card><CardContent><Empty>Create a workspace first.</Empty></CardContent></Card>;
  return (
    <Card><CardHeader><CardTitle>Assign members</CardTitle></CardHeader><CardContent>
      <div className="mb-4 max-w-sm space-y-1.5">
        <Label htmlFor="member-ws">Workspace</Label>
        <NativeSelect id="member-ws" className="w-full" value={current} onChange={(e) => setKey(e.target.value)}>
          <option value="">Choose a workspace</option>
          {workspaces.map((w) => <option key={w.key} value={w.key}>{w.key} · {w.name}</option>)}
        </NativeSelect>
      </div>
      {current && loadedKey === current && <ul className="grid gap-2 sm:grid-cols-2">
        {users.map((u) => {
          const admin = u.role === "admin";
          return (
            <li key={u.username}>
              <Label className="flex items-center gap-3 rounded-lg border px-3 py-2 font-normal">
                <Checkbox disabled={admin} checked={admin || members.includes(u.username)}
                  onCheckedChange={(v) => setMembers((m) => (v === true ? [...m, u.username] : m.filter((x) => x !== u.username)))} />
                <span className="min-w-0 flex-1 truncate">{u.display_name} <span className="text-xs text-muted-foreground">@{u.username}</span></span>
                <Badge variant={admin ? "rose" : u.role === "lead" ? "indigo" : "teal"}>{admin ? "admin · always" : u.role}</Badge>
              </Label>
            </li>
          );
        })}
      </ul>}
      <div className="mt-4 flex items-center gap-3">
        <Button disabled={busy || !current || loadedKey !== current} onClick={save}>Save members</Button>
        <Link href="/users" className="text-sm text-primary underline">Add a new user →</Link>
      </div>
    </CardContent></Card>
  );
}
