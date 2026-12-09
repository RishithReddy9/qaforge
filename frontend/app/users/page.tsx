"use client";
import { useCallback, useEffect, useState } from "react";
import { get, send, fmtDate } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useToast } from "../lib/toast";
import { Badge, Btn, Card, Empty, ErrorNote, PageHeader, SkeletonRows, Table } from "../components/ui";
import { Field, inputCls } from "../components/AuthCard";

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
      <PageHeader kicker="Admin" title="Users and roles" tour="users-head"><Btn onClick={() => setAdding(!adding)}>{adding ? "Close" : "Add user"}</Btn></PageHeader>
      <ErrorNote error={error} />
      {data?.role_source === "policy_only" ? <p className="text-sm text-muted mb-4">Roles come only from <code>policy.yaml</code>. Edit it and apply the change through governance.</p>
        : <p className="text-sm text-muted mb-4">Roles set here are saved and audited. A name listed under <code>roles.assignments</code> in <code>policy.yaml</code> always wins over what you set here. MFA is required for: {(data?.mfa_required_roles || []).join(", ") || "no roles"}.</p>}

      {shown && (
        <div className="mb-5 rounded-xl border border-amber/40 bg-amber-soft p-4 text-sm qf-pop">
          <div className="font-medium text-navy">Temporary password for @{shown.username}</div>
          {shown.password ? <><code className="block mt-1 text-base select-all">{shown.password}</code><p className="text-xs text-muted mt-1">Shown once. Share it privately. They must choose a new one at first sign-in.</p></> : <p className="text-xs text-muted">The password you typed was used. They must change it at first sign-in.</p>}
          <Btn small kind="secondary" onClick={() => setShown(null)}>Done</Btn>
        </div>
      )}

      {adding && (
        <Card title="New user" className="mb-5">
          <form onSubmit={create} className="grid sm:grid-cols-2 gap-x-4 max-w-2xl">
            <Field label="Username"><input className={inputCls} value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
            <Field label="Display name"><input className={inputCls} value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} /></Field>
            <Field label="Email"><input className={inputCls} type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
            <Field label="Role"><select className={inputCls} value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{(data?.roles || ["tester", "lead", "admin"]).map((r: string) => <option key={r}>{r}</option>)}</select></Field>
            <div className="sm:col-span-2"><Btn type="submit" disabled={!f.username}>Create and generate password</Btn></div>
          </form>
        </Card>
      )}

      <Card>
        {!data && !error ? <SkeletonRows rows={5} /> : !data?.users?.length ? <Empty>No users yet.</Empty> : (
          <Table head={["User", "Role", "MFA", "Last sign-in", "Status", ""]}>
            {data.users.map((u: any) => {
              const self = u.username === me?.username;
              return (
                <tr key={u.username} className="border-t border-line align-top">
                  <td className="py-2.5 pr-3"><div className="font-medium text-navy">{u.display_name}</div><div className="text-xs text-muted">@{u.username}</div></td>
                  <td className="py-2.5 pr-3">
                    {pinned[u.username] ? <Badge tone="indigo" title="Pinned in policy.yaml">{u.role} · policy</Badge> : (
                      <select aria-label={`Role for ${u.username}`} className="rounded-md border border-line bg-white px-2 py-1 text-sm" value={u.role} disabled={data.role_source === "policy_only"}
                        onChange={(e) => act(() => send(`/api/auth/users/${u.username}`, { role: e.target.value }, "PATCH"), `${u.username} is now ${e.target.value}.`)}>
                        {data.roles.map((r: string) => <option key={r}>{r}</option>)}
                      </select>)}
                  </td>
                  <td className="py-2.5 pr-3">{u.mfa_enabled ? <Badge tone="teal">on</Badge> : <Badge tone={u.mfa_required ? "amber" : "gray"}>{u.mfa_required ? "needed" : "off"}</Badge>}</td>
                  <td className="py-2.5 pr-3 text-muted">{fmtDate(u.last_login_at)}</td>
                  <td className="py-2.5 pr-3">{u.disabled ? <Badge tone="rose">disabled</Badge> : u.locked ? <Badge tone="amber">locked</Badge> : u.must_change_password ? <Badge tone="amber">new password due</Badge> : <Badge tone="teal">active</Badge>}</td>
                  <td className="py-2.5">
                    <div className="flex flex-wrap gap-1.5 justify-end">
                      {u.locked && <Btn small kind="secondary" onClick={() => act(() => send(`/api/auth/users/${u.username}/unlock`), "Unlocked.")}>Unlock</Btn>}
                      <Btn small kind="secondary" onClick={() => { if (confirm(`Reset the password for @${u.username}? They are signed out everywhere.`)) act(async () => { const r = await send(`/api/auth/users/${u.username}/reset-password`); setShown({ username: u.username, password: r.temporary_password }); }, "Password reset."); }}>Reset password</Btn>
                      {u.mfa_enabled && <Btn small kind="secondary" onClick={() => { if (confirm(`Remove MFA for @${u.username}? They must enrol again at next sign-in.`)) act(() => send(`/api/auth/users/${u.username}/reset-mfa`), "MFA reset."); }}>Reset MFA</Btn>}
                      <Btn small kind="secondary" onClick={() => act(() => send(`/api/auth/users/${u.username}/revoke-sessions`), "Signed out everywhere.")}>Sign out</Btn>
                      {!self && <Btn small kind={u.disabled ? "secondary" : "danger"} onClick={() => act(() => send(`/api/auth/users/${u.username}`, { disabled: !u.disabled }, "PATCH"), u.disabled ? "Enabled." : "Disabled.")}>{u.disabled ? "Enable" : "Disable"}</Btn>}
                    </div>
                  </td>
                </tr>
              );
            })}
          </Table>
        )}
      </Card>
    </div>
  );
}
