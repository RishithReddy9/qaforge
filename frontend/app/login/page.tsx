"use client";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { send, ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import AuthCard, { btnCls, Field, FormError, inputCls } from "../components/AuthCard";
import MfaEnroll from "../components/MfaEnroll";

type Step = "password" | "code" | "enroll";

function Login() {
  const { refresh, status } = useAuth();
  const router = useRouter();
  const next = useSearchParams().get("next") || "/";
  const [step, setStep] = useState<Step>("password");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const done = async () => { await refresh(); router.replace(next.startsWith("/") ? next : "/"); };
  const run = async (fn: () => Promise<void>) => {
    setErr(""); setBusy(true);
    try { await fn(); } catch (e: any) { setErr(e instanceof ApiError ? e.message : "Can't reach the QAForge API. Is the backend running?"); } finally { setBusy(false); }
  };

  const submitPassword = (e: React.FormEvent) => { e.preventDefault(); run(async () => {
    const r = await send("/api/auth/login", { username, password });
    if (r.stage === "mfa_required") setStep("code");
    else if (r.stage === "mfa_enroll") setStep("enroll");
    else await done();
  }); };
  const submitCode = (e: React.FormEvent) => { e.preventDefault(); run(async () => {
    await send("/api/auth/mfa/verify", { code });
    await done();
  }); };

  if (step === "enroll") return <AuthCard title="Set up two-step verification" subtitle="Your role requires it. This takes a minute."><MfaEnroll onDone={done} /></AuthCard>;

  if (step === "code") return (
    <AuthCard title="Enter your code" subtitle={recovery ? "Use one of your saved recovery codes. Each works once." : "Open your authenticator app and enter the 6-digit code."}>
      <form onSubmit={submitCode}>
        <FormError text={err} />
        <Field label={recovery ? "Recovery code" : "6-digit code"}>
          <input autoFocus className={`${inputCls} ${recovery ? "" : "text-center tracking-[.4em] text-lg"}`} inputMode={recovery ? "text" : "numeric"} autoComplete="one-time-code"
            value={code} onChange={(e) => setCode(recovery ? e.target.value : e.target.value.replace(/\D/g, "").slice(0, 6))} placeholder={recovery ? "xxxx-xxxx" : "000000"} />
        </Field>
        <button className={btnCls} disabled={busy || !code}>{busy ? "Checking…" : "Verify"}</button>
        <div className="mt-4 flex justify-between text-sm">
          <button type="button" className="text-indigo underline" onClick={() => { setRecovery(!recovery); setCode(""); setErr(""); }}>{recovery ? "Use authenticator code" : "Use a recovery code"}</button>
          <button type="button" className="text-muted underline" onClick={async () => { try { await send("/api/auth/logout"); } catch {} setStep("password"); setPassword(""); setCode(""); setErr(""); }}>Start over</button>
        </div>
      </form>
    </AuthCard>
  );

  return (
    <AuthCard title="Sign in" subtitle="Welcome back. Use your QAForge account.">
      <form onSubmit={submitPassword}>
        <FormError text={err} />
        <Field label="Username"><input autoFocus className={inputCls} autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} /></Field>
        <Field label="Password"><input className={inputCls} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <button className={btnCls} disabled={busy || !username || !password}>{busy ? "Signing in…" : "Continue"}</button>
        <p className="text-xs text-muted mt-4">Forgot your password? Ask an admin to reset it{status?.sso_proxy ? ", or use your company single sign-on" : ""}.</p>
      </form>
    </AuthCard>
  );
}

export default function Page() { return <Suspense><Login /></Suspense>; }
