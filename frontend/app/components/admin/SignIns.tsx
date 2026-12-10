"use client";
// Governance & security → Access: who is signed in right now (with revoke), failed logins and lockouts.
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { fmtDate, send } from "../../lib/api";
import { useToast } from "../../lib/toast";
import { useLoad } from "../../lib/useLoad";
import { Empty, ErrorNote, Stat, Verdict } from "../qf";

const LABELS: Record<string, [string, "teal" | "amber" | "rose" | "gray"]> = {
  login_success: ["signed in", "teal"],
  login_password_ok: ["password ok, MFA pending", "gray"],
  login_failed: ["login failed", "amber"],
  login_blocked_locked: ["tried while locked", "rose"],
  account_locked: ["account locked", "rose"],
  mfa_failed: ["wrong MFA code", "amber"],
  recovery_code_used: ["recovery code used", "amber"],
  logout: ["signed out", "gray"],
  user_unlocked: ["unlocked by admin", "gray"],
  session_revoked: ["session revoked", "gray"],
  sessions_revoked: ["all sessions revoked", "gray"],
  password_reset_by_admin: ["password reset by admin", "gray"],
  mfa_reset_by_admin: ["MFA reset by admin", "gray"],
};

export function SignIns() {
  const sessions = useLoad<any>("/api/auth/admin/sessions");
  const log = useLoad<any>("/api/auth/admin/events?days=7&limit=100");
  const { toast } = useToast();
  const [err, setErr] = useState<string | null>(null);

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setErr(null);
    try { await fn(); toast(done, "success"); } catch (e: any) { setErr(String(e.message || e)); }
    sessions.load(); log.load();
  };

  if (sessions.error || log.error) return <ErrorNote error={sessions.error || log.error} />;
  if (!sessions.data || !log.data) return <Empty>Loading…</Empty>;
  if (!log.data.auth_enabled) return <Empty>Sign-in is off (QAFORGE_AUTH=off), so there are no sessions or login events to show.</Empty>;

  const day = log.data.last_24h;
  const locked: any[] = log.data.locked;
  return (
    <div className="space-y-5">
      <ErrorNote error={err} />
      <Verdict tone={locked.length ? "bad" : day.failed ? "warn" : "ok"} word={locked.length ? `${locked.length} locked` : day.failed ? `${day.failed} failed` : "Quiet"}
        aside={<>
          <Stat label="Signed in" value={day.signed_in} />
          <Stat label="Failed" value={day.failed} tone={day.failed ? "amber" : "teal"} />
          <Stat label="Lockouts" value={day.lockouts} tone={day.lockouts ? "rose" : "teal"} />
        </>}>
        Sign-in activity in the last 24 hours.
      </Verdict>

      {locked.length > 0 && (
        <Card><CardHeader><CardTitle>Locked accounts</CardTitle></CardHeader><CardContent>
          <ul className="divide-y divide-border text-sm">
            {locked.map((u) => (
              <li key={u.username} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span><b>@{u.username}</b> <span className="text-xs text-muted-foreground">locked until {fmtDate(u.until)}</span></span>
                <Button size="sm" variant="outline" onClick={() => act(() => send(`/api/auth/users/${encodeURIComponent(u.username)}/unlock`), `@${u.username} unlocked.`)}>Unlock</Button>
              </li>
            ))}
          </ul>
        </CardContent></Card>
      )}

      <Card><CardHeader><CardTitle>Active sessions</CardTitle></CardHeader><CardContent>
        {!sessions.data.sessions.length ? <Empty>Nobody is signed in.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>User</TableHead><TableHead>Device</TableHead><TableHead>IP</TableHead><TableHead>Last active</TableHead><TableHead></TableHead></TableRow></TableHeader><TableBody>
            {sessions.data.sessions.map((s: any) => (
              <TableRow key={s.id}>
                <TableCell data-label="User" className="py-2 pr-3 text-sm font-semibold">@{s.username}</TableCell>
                <TableCell data-label="Device" className="max-w-64 truncate pr-3 text-xs" title={s.user_agent}>{s.user_agent || "Unknown device"}</TableCell>
                <TableCell data-label="IP" className="pr-3 font-mono text-xs">{s.ip || "—"}</TableCell>
                <TableCell data-label="Last active" className="pr-3 text-xs text-muted-foreground">{fmtDate(s.last_seen)}</TableCell>
                <TableCell data-label="Session" className="text-right">
                  {s.current ? <Badge variant="teal">this device</Badge>
                    : <Button size="sm" variant="outline" onClick={() => act(() => send(`/api/auth/admin/sessions/${s.id}`, {}, "DELETE"), `Session ended for @${s.username}.`)}>Revoke</Button>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>

      <Card><CardHeader><CardTitle>Login and lockout events, last 7 days</CardTitle></CardHeader><CardContent>
        {!log.data.events.length ? <Empty>No sign-in events yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>When</TableHead><TableHead>Event</TableHead><TableHead>Account</TableHead><TableHead>By</TableHead><TableHead>IP</TableHead></TableRow></TableHeader><TableBody>
            {log.data.events.map((e: any, i: number) => {
              const [label, tone] = LABELS[e.action] || [e.action.replace(/_/g, " "), "gray"];
              return (
                <TableRow key={`${e.ts}-${i}`}>
                  <TableCell data-label="When" className="py-1.5 pr-3 text-xs text-muted-foreground">{fmtDate(e.ts)}</TableCell>
                  <TableCell data-label="Event" className="pr-3"><Badge variant={tone}>{label}</Badge></TableCell>
                  <TableCell data-label="Account" className="pr-3 text-xs">{e.account || "—"}</TableCell>
                  <TableCell data-label="By" className="pr-3 text-xs">{e.actor}</TableCell>
                  <TableCell data-label="IP" className="font-mono text-xs">{e.ip || "—"}</TableCell>
                </TableRow>
              );
            })}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}
