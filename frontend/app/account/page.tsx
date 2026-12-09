"use client";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { get, send, fmtDate, ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useTheme } from "../lib/theme";
import { useToast } from "../lib/toast";
import { Badge, Btn, Card, PageHeader } from "../components/ui";
import { Field, FormError, inputCls } from "../components/AuthCard";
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

  return (
    <div className="max-w-3xl">
      <PageHeader kicker="Account" title="Account and security" />
      {forced && <div className="mb-4 rounded-lg bg-amber-soft text-amber text-sm px-3 py-2.5" role="alert">Choose a new password to continue. The one you were given is temporary.</div>}

      <div className="space-y-5">
        <Card title="Profile">
          <dl className="grid sm:grid-cols-2 gap-x-6 gap-y-2 text-sm">
            <div><dt className="text-muted text-xs">Name</dt><dd>{me.display_name}</dd></div>
            <div><dt className="text-muted text-xs">Username</dt><dd>@{me.username}</dd></div>
            <div><dt className="text-muted text-xs">Role</dt><dd><Badge tone="indigo">{me.role}</Badge> <span className="text-xs text-muted ml-1">set by {me.role_source === "policy" ? "governance policy" : me.role_source === "admin" ? "an admin" : "the default role"}</span></dd></div>
            <div><dt className="text-muted text-xs">What you can approve</dt><dd className="flex flex-wrap gap-1">{Object.entries(me.permissions?.gates || {}).filter(([, v]) => v).map(([g]) => <Badge key={g}>{g}</Badge>)}{!Object.values(me.permissions?.gates || {}).some(Boolean) && <span className="text-muted">nothing yet</span>}</dd></div>
          </dl>
        </Card>

        {me.auth_enabled && <Card title="Password">
          <form onSubmit={changePw} className="max-w-sm">
            <FormError text={pwErr} />
            <Field label="Current password"><input className={inputCls} type="password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></Field>
            <Field label="New password" hint={`At least ${min} characters.`}><input className={inputCls} type="password" autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} /></Field>
            <Field label="Confirm new password"><input className={inputCls} type="password" autoComplete="new-password" value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} /></Field>
            <Btn type="submit" disabled={!pw.current || pw.next.length < min}>Change password</Btn>
          </form>
        </Card>}

        {me.auth_enabled && <Card title="Two-step verification" actions={me.mfa_enabled ? <Badge tone="teal">On</Badge> : <Badge tone="amber">Off</Badge>}>
          {codes ? (
            <div><p className="text-sm mb-2">New recovery codes. Old ones no longer work. They will not be shown again.</p>
              <div className="grid grid-cols-2 gap-2 font-mono text-sm bg-canvas border border-line rounded-lg p-3 max-w-sm mb-3">{codes.map((c) => <div key={c}>{c}</div>)}</div>
              <Btn kind="secondary" onClick={() => setCodes(null)}>I saved them</Btn></div>
          ) : enrolling ? (
            <div className="max-w-sm"><MfaEnroll onDone={async () => { setEnrolling(false); await refresh(); toast("MFA is on.", "success"); }} /></div>
          ) : sens.mode ? (
            <form onSubmit={runSens} className="max-w-sm">
              <p className="text-sm mb-3">{sens.mode === "disable" ? "Confirm with your password and a current code to turn MFA off." : "Confirm with your password and a current code to get new recovery codes."}</p>
              <FormError text={sens.err} />
              <Field label="Password"><input className={inputCls} type="password" value={sens.password} onChange={(e) => setSens({ ...sens, password: e.target.value })} /></Field>
              <Field label="Authenticator code"><input className={inputCls} inputMode="numeric" value={sens.code} onChange={(e) => setSens({ ...sens, code: e.target.value })} /></Field>
              <div className="flex gap-2"><Btn type="submit" kind={sens.mode === "disable" ? "danger" : "primary"}>Confirm</Btn><Btn kind="secondary" onClick={() => setSens({ mode: null, password: "", code: "", err: "" })}>Cancel</Btn></div>
            </form>
          ) : me.mfa_enabled ? (
            <div className="flex flex-wrap gap-2 items-center">
              <Btn kind="secondary" onClick={() => setSens({ mode: "codes", password: "", code: "", err: "" })}>New recovery codes</Btn>
              {me.mfa_required ? <span className="text-xs text-muted">Your role requires MFA, so it can’t be turned off.</span> : <Btn kind="secondary" onClick={() => setSens({ mode: "disable", password: "", code: "", err: "" })}>Turn off</Btn>}
            </div>
          ) : <div><p className="text-sm text-muted mb-3">Add a second step to sign-in using an authenticator app.</p><Btn onClick={() => setEnrolling(true)}>Set up MFA</Btn></div>}
        </Card>}

        {me.auth_enabled && <Card title="Where you’re signed in" actions={<Btn small kind="secondary" onClick={async () => { for (const s of sessions.filter((x) => !x.current)) await send(`/api/auth/sessions/${s.id}`, {}, "DELETE"); toast("Other sessions ended.", "success"); load(); }}>Sign out everywhere else</Btn>}>
          <ul className="divide-y divide-line text-sm">
            {sessions.map((s) => (
              <li key={s.id} className="py-2.5 flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0"><div className="truncate">{s.user_agent || "Unknown device"} {s.current && <Badge tone="teal">this device</Badge>}</div><div className="text-xs text-muted">{s.ip || "—"} · last active {fmtDate(s.last_seen)}</div></div>
                {!s.current && <Btn small kind="secondary" onClick={() => end(s.id)}>End</Btn>}
              </li>
            ))}
            {!sessions.length && <li className="py-2 text-muted">No other sessions.</li>}
          </ul>
        </Card>}

        <Card title="Appearance and help">
          <div className="flex flex-wrap gap-2 items-center">
            {(["system", "light", "dark"] as const).map((t) => <Btn key={t} small kind={theme === t ? "primary" : "secondary"} onClick={() => setTheme(t)}>{t[0].toUpperCase() + t.slice(1)}</Btn>)}
            <span className="w-px h-6 bg-line mx-1" />
            <Btn small kind="secondary" onClick={() => start("main")}>Replay the tour</Btn>
          </div>
        </Card>
      </div>
    </div>
  );
}

export default function Page() { return <Suspense><Account /></Suspense>; }
