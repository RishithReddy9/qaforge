"use client";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { useCallback, useEffect, useState } from "react";
import { get, send, fmtDate } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useToast } from "../lib/toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, PageHeader, SkeletonRows } from "../components/qf";
import { Field } from "../components/AuthCard";

export default function Users() {
  const { me } = useAuth();
  const { toast } = useToast();
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [f, setF] = useState({ username: "", display_name: "", email: "", role: "tester" });
  const [shown, setShown] = useState<{ username: string; password: string } | null>(null);

  const load = useCallback(() => get("/api/auth/users").then((d) => { setData(d); setError(null); }).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  const act = async (fn: () => Promise<any>, ok: string) => { try { await fn(); toast(ok, "success"); load(); } catch (e: any) { toast(e.message, "error"); } };
  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const r = await send("/api/auth/users", f);
      setShown({ username: r.user.username, password: r.temporary_password }); setAdding(false); setF({ username: "", display_name: "", email: "", role: "tester" }); load();
    } catch (e: any) { toast(e.message, "error"); }
  };

  if (me && !me.permissions?.manage_users) return <><PageHeader title="Users" /><Empty>Only admins can manage users.</Empty></>;
  const pinned = data?.assignments || {};
  return (
    <div>
      <PageHeader kicker="Admin" title="Users and roles" tour="users-head"><Button onClick={() => setAdding(!adding)}>{adding ? "Close" : "Add user"}</Button></PageHeader>
      <ErrorNote error={error} />
      {data?.role_source === "policy_only" ? <p className="text-sm text-muted-foreground mb-4">Roles come only from <code>policy.yaml</code>. Edit it and apply the change through governance.</p>
        : <p className="text-sm text-muted-foreground mb-4">Roles set here are saved and audited. A name listed under <code>roles.assignments</code> in <code>policy.yaml</code> always wins over what you set here. MFA is required for: {(data?.mfa_required_roles || []).join(", ") || "no roles"}.</p>}

      {shown && (
        <Alert className="qf-pop mb-5 border-amber/40 bg-amber-soft text-sm">
          <AlertTitle className="text-heading">Temporary password for @{shown.username}</AlertTitle><AlertDescription className="text-foreground">
          {shown.password ? <><code className="block mt-1 text-base select-all">{shown.password}</code><p className="text-xs text-muted-foreground mt-1">Shown once. Share it privately. They must choose a new one at first sign-in.</p></> : <p className="text-xs text-muted-foreground">The password you typed was used. They must change it at first sign-in.</p>}
          <Button className="mt-3" size="sm" variant="outline" onClick={() => setShown(null)}>Done</Button></AlertDescription>
        </Alert>
      )}

      {adding && (
        <Card className="mb-5"><CardHeader><CardTitle>New user</CardTitle></CardHeader><CardContent>
          <form onSubmit={create} className="grid sm:grid-cols-2 gap-x-4 max-w-2xl">
            <Field label="Username"><Input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
            <Field label="Display name"><Input value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} /></Field>
            <Field label="Email"><Input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
            <Field label="Role"><NativeSelect value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{(data?.roles || ["tester", "lead", "admin"]).map((r: string) => <option key={r}>{r}</option>)}</NativeSelect></Field>
            <div className="sm:col-span-2"><Button type="submit" disabled={!f.username}>Create and generate password</Button></div>
          </form>
        </CardContent></Card>
      )}

      <Card><CardContent>
        {!data && !error ? <SkeletonRows rows={5} /> : !data?.users?.length ? <Empty>No users yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>User</TableHead><TableHead>Role</TableHead><TableHead>MFA</TableHead><TableHead>Last sign-in</TableHead><TableHead>Status</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {data.users.map((u: any) => {
              const self = u.username === me?.username;
              return (
                <TableRow key={u.username} className="border-t border-border align-top">
                  <TableCell className="py-2.5 pr-3"><div className="font-medium text-heading">{u.display_name}</div><div className="text-xs text-muted-foreground">@{u.username}</div></TableCell>
                  <TableCell className="py-2.5 pr-3">
                    {pinned[u.username] ? <Badge variant="indigo" title="Pinned in policy.yaml">{u.role} · policy</Badge> : (
                      <NativeSelect aria-label={`Role for ${u.username}`} size="sm" value={u.role} disabled={data.role_source === "policy_only"}
                        onChange={(e) => act(() => send(`/api/auth/users/${u.username}`, { role: e.target.value }, "PATCH"), `${u.username} is now ${e.target.value}.`)}>
                        {data.roles.map((r: string) => <option key={r}>{r}</option>)}
                      </NativeSelect>)}
                  </TableCell>
                  <TableCell className="py-2.5 pr-3">{u.mfa_enabled ? <Badge variant="teal">on</Badge> : <Badge variant={u.mfa_required ? "amber" : "gray"}>{u.mfa_required ? "needed" : "off"}</Badge>}</TableCell>
                  <TableCell className="py-2.5 pr-3 text-muted-foreground">{fmtDate(u.last_login_at)}</TableCell>
                  <TableCell className="py-2.5 pr-3">{u.disabled ? <Badge variant="rose">disabled</Badge> : u.locked ? <Badge variant="amber">locked</Badge> : u.must_change_password ? <Badge variant="amber">new password due</Badge> : <Badge variant="teal">active</Badge>}</TableCell>
                  <TableCell className="py-2.5">
                    <div className="flex flex-wrap gap-1.5 justify-end">
                      {u.locked && <Button size="sm" variant="outline" onClick={() => act(() => send(`/api/auth/users/${u.username}/unlock`), "Unlocked.")}>Unlock</Button>}
                      <Button size="sm" variant="outline" onClick={() => { if (confirm(`Reset the password for @${u.username}? They are signed out everywhere.`)) act(async () => { const r = await send(`/api/auth/users/${u.username}/reset-password`); setShown({ username: u.username, password: r.temporary_password }); }, "Password reset."); }}>Reset password</Button>
                      {u.mfa_enabled && <Button size="sm" variant="outline" onClick={() => { if (confirm(`Remove MFA for @${u.username}? They must enrol again at next sign-in.`)) act(() => send(`/api/auth/users/${u.username}/reset-mfa`), "MFA reset."); }}>Reset MFA</Button>}
                      <Button size="sm" variant="outline" onClick={() => act(() => send(`/api/auth/users/${u.username}/revoke-sessions`), "Signed out everywhere.")}>Sign out</Button>
                      {!self && <Button size="sm" variant={u.disabled ? "outline" : "danger"} onClick={() => act(() => send(`/api/auth/users/${u.username}`, { disabled: !u.disabled }, "PATCH"), u.disabled ? "Enabled." : "Disabled.")}>{u.disabled ? "Enable" : "Disable"}</Button>}
                    </div>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}
