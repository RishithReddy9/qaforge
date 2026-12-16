"use client";
import { Separator } from "@/components/ui/separator";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Input } from "@/components/ui/input";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { get, send, fmtDate, ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useTheme } from "../lib/theme";
import { useToast } from "../lib/toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PageHeader } from "../components/qf";
import { Field, FormError } from "../components/AuthCard";
import MfaEnroll from "../components/MfaEnroll";
import { useTour } from "../components/Tour";

function Account() {
  const { me, status, refresh } = useAuth();
  const { theme, setTheme } = useTheme();
  const { start } = useTour();
  const { toast } = useToast();
  const router = useRouter();
  const forced = useSearchParams().get("force") === "1" || !!me?.must_change_password;
  const [pw, setPw] = useState({ current: "", next: "", confirm: "" });
  const [pwErr, setPwErr] = useState("");
  const [sessions, setSessions] = useState<any[]>([]);
  const [enrolling, setEnrolling] = useState(false);
  const [sens, setSens] = useState<{ mode: "disable" | "codes" | null; password: string; code: string; err: string }>({ mode: null, password: "", code: "", err: "" });
  const [codes, setCodes] = useState<string[] | null>(null);
  const min = status?.password_min_length ?? 12;

  const load = useCallback(() => { if (me?.auth_enabled) get("/api/auth/sessions").then(setSessions).catch(() => {}); }, [me?.auth_enabled]);
  useEffect(load, [load]);
  if (!me) return null;

  const changePw = async (e: React.FormEvent) => {
    e.preventDefault(); setPwErr("");
    if (pw.next !== pw.confirm) { setPwErr("The new passwords do not match."); return; }
    try {
      await send("/api/auth/password", { current: pw.current, new: pw.next });
      setPw({ current: "", next: "", confirm: "" });
      await refresh(); toast("Password changed. Your other sessions were signed out.", "success");
      if (forced) router.replace("/");
    } catch (e: any) { setPwErr(e.message); }
  };
  const runSens = async (e: React.FormEvent) => {
    e.preventDefault(); setSens({ ...sens, err: "" });
    try {
      if (sens.mode === "disable") { await send("/api/auth/mfa/disable", { password: sens.password, code: sens.code }); toast("MFA turned off.", "success"); }
      else { const r = await send("/api/auth/mfa/recovery-codes", { password: sens.password, code: sens.code }); setCodes(r.recovery_codes); }
      setSens({ mode: null, password: "", code: "", err: "" }); await refresh();
    } catch (e: any) { setSens((s) => ({ ...s, err: e instanceof ApiError ? e.message : "Failed" })); }
  };
  const end = async (id: string) => { await send(`/api/auth/sessions/${id}`, {}, "DELETE"); toast("Session ended.", "success"); load(); };

  const microsoft = me.session?.amr === "entra";
  return (
    <div className="max-w-3xl">
      <PageHeader kicker="Account" title="Account and security" />
      {forced && <Alert className="mb-5 border-amber/40 bg-amber-soft"><AlertTitle className="text-amber">Choose a new password to continue</AlertTitle><AlertDescription className="text-amber">The one you were given is temporary.</AlertDescription></Alert>}

      <div className="space-y-5">
        <Card><CardHeader><CardTitle>Profile</CardTitle></CardHeader><CardContent>
          <dl className="grid sm:grid-cols-2 gap-x-6 gap-y-2 text-sm">
            <div><dt className="text-muted-foreground text-xs">Name</dt><dd>{me.display_name}</dd></div>
            <div><dt className="text-muted-foreground text-xs">Username</dt><dd>@{me.username}</dd></div>
            <div><dt className="text-muted-foreground text-xs">Role</dt><dd><Badge variant="indigo">{me.role}</Badge> <span className="text-xs text-muted-foreground ml-1">set by {me.role_source === "policy" ? "governance policy" : me.role_source === "admin" ? "an admin" : "the default role"}</span></dd></div>
            <div><dt className="text-muted-foreground text-xs">What you can approve</dt><dd className="flex flex-wrap gap-1">{Object.entries(me.permissions?.gates || {}).filter(([, v]) => v).map(([g]) => <Badge key={g}>{g}</Badge>)}{!Object.values(me.permissions?.gates || {}).some(Boolean) && <span className="text-muted-foreground">nothing yet</span>}</dd></div>
          </dl>
        </CardContent></Card>

        {microsoft && <Card><CardHeader><CardTitle>Password and two-step verification</CardTitle></CardHeader><CardContent>
          <p className="text-sm text-muted-foreground">You sign in with your Microsoft work account. Your password, MFA and role are managed in Microsoft Entra ID.</p>
        </CardContent></Card>}

        {me.auth_enabled && !microsoft && <Card><CardHeader><CardTitle>Password</CardTitle></CardHeader><CardContent>
          <form onSubmit={changePw} className="max-w-sm">
            <FormError text={pwErr} />
            <Field label="Current password"><Input type="password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></Field>
            <Field label="New password" hint={`At least ${min} characters.`}><Input type="password" autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} /></Field>
            <Field label="Confirm new password"><Input type="password" autoComplete="new-password" value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} /></Field>
            <Button type="submit" disabled={!pw.current || pw.next.length < min}>Change password</Button>
          </form>
        </CardContent></Card>}

        {me.auth_enabled && !microsoft && <Card><CardHeader><CardTitle>Two-step verification</CardTitle><CardAction>{me.mfa_enabled ? <Badge variant="teal">On</Badge> : <Badge variant="amber">Off</Badge>}</CardAction></CardHeader><CardContent>
          {codes ? (
            <div><p className="text-sm mb-2">New recovery codes. Old ones no longer work. They will not be shown again.</p>
              <div className="grid grid-cols-2 gap-2 font-mono text-sm bg-muted border border-border rounded-lg p-3 max-w-sm mb-3">{codes.map((c) => <div key={c}>{c}</div>)}</div>
              <Button variant="outline" onClick={() => setCodes(null)}>I saved them</Button></div>
          ) : enrolling ? (
            <div className="max-w-sm"><MfaEnroll onDone={async () => { setEnrolling(false); await refresh(); toast("MFA is on.", "success"); }} /></div>
          ) : sens.mode ? (
            <form onSubmit={runSens} className="max-w-sm">
              <p className="text-sm mb-3">{sens.mode === "disable" ? "Confirm with your password and a current code to turn MFA off." : "Confirm with your password and a current code to get new recovery codes."}</p>
              <FormError text={sens.err} />
              <Field label="Password"><Input type="password" value={sens.password} onChange={(e) => setSens({ ...sens, password: e.target.value })} /></Field>
              <Field label="Authenticator code"><Input inputMode="numeric" value={sens.code} onChange={(e) => setSens({ ...sens, code: e.target.value })} /></Field>
              <div className="flex gap-2"><Button type="submit" variant={sens.mode === "disable" ? "danger" : "default"}>Confirm</Button><Button variant="outline" onClick={() => setSens({ mode: null, password: "", code: "", err: "" })}>Cancel</Button></div>
            </form>
          ) : me.mfa_enabled ? (
            <div className="flex flex-wrap gap-2 items-center">
              <Button variant="outline" onClick={() => setSens({ mode: "codes", password: "", code: "", err: "" })}>New recovery codes</Button>
              {me.mfa_required ? <span className="text-xs text-muted-foreground">Your role requires MFA, so it can’t be turned off.</span> : <Button variant="outline" onClick={() => setSens({ mode: "disable", password: "", code: "", err: "" })}>Turn off</Button>}
            </div>
          ) : <div><p className="text-sm text-muted-foreground mb-3">Add a second step to sign-in using an authenticator app.</p><Button onClick={() => setEnrolling(true)}>Set up MFA</Button></div>}
        </CardContent></Card>}

        {me.auth_enabled && <Card><CardHeader><CardTitle>Where you’re signed in</CardTitle><CardAction>{<Button size="sm" variant="outline" onClick={async () => { for (const s of sessions.filter((x) => !x.current)) await send(`/api/auth/sessions/${s.id}`, {}, "DELETE"); toast("Other sessions ended.", "success"); load(); }}>Sign out everywhere else</Button>}</CardAction></CardHeader><CardContent>
          <ul className="divide-y divide-border text-sm">
            {sessions.map((s) => (
              <li key={s.id} className="py-2.5 flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0"><div className="truncate">{s.user_agent || "Unknown device"} {s.current && <Badge variant="teal">this device</Badge>}</div><div className="text-xs text-muted-foreground">{s.ip || "—"} · last active {fmtDate(s.last_seen)}</div></div>
                {!s.current && <Button size="sm" variant="outline" onClick={() => end(s.id)}>End</Button>}
              </li>
            ))}
            {!sessions.length && <li className="py-2 text-muted-foreground">No other sessions.</li>}
          </ul>
        </CardContent></Card>}

        <Card><CardHeader><CardTitle>Appearance and help</CardTitle></CardHeader><CardContent>
          <div className="flex flex-wrap gap-2 items-center">
            {(["system", "light", "dark"] as const).map((t) => <Button key={t} size="sm" variant={theme === t ? "default" : "outline"} onClick={() => setTheme(t)}>{t[0].toUpperCase() + t.slice(1)}</Button>)}
            <Separator orientation="vertical" className="mx-1 h-6" />
            <Button size="sm" variant="outline" onClick={() => start("main")}>Replay the tour</Button>
          </div>
        </CardContent></Card>
      </div>
    </div>
  );
}

export default function Page() { return <Suspense><Account /></Suspense>; }
