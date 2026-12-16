"use client";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { API, send, ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import AuthCard, { Field, FormError } from "../components/AuthCard";
import MfaEnroll from "../components/MfaEnroll";

type Step = "password" | "code" | "enroll";

// short codes the server puts in ?sso_error= after a Microsoft sign-in that did not work (never personal data)
const SSO_ERRORS: Record<string, string> = {
  no_role: "Your Microsoft account has no QAForge role yet. Ask an admin to assign you one in Entra ID.",
  disabled: "This account is disabled in QAForge. Ask an admin.",
  cancelled: "Microsoft sign-in was cancelled, or your account is not allowed to use QAForge.",
  expired: "The Microsoft sign-in took too long or started in another browser. Try again.",
  not_configured: "Microsoft sign-in is not set up on this server.",
  unreachable: "Could not reach Microsoft. Try again.",
};

function Login() {
  const { refresh, status } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next") || "/";
  const ssoError = params.get("sso_error");
  const [step, setStep] = useState<Step>("password");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState(false);
  const [err, setErr] = useState(ssoError ? SSO_ERRORS[ssoError] || "Microsoft sign-in did not work. Try again or ask an admin." : "");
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
          <Input autoFocus className={recovery ? "" : "h-11 text-center text-lg tracking-[.4em]"} inputMode={recovery ? "text" : "numeric"} autoComplete="one-time-code"
            value={code} onChange={(e) => setCode(recovery ? e.target.value : e.target.value.replace(/\D/g, "").slice(0, 6))} placeholder={recovery ? "xxxx-xxxx" : "000000"} />
        </Field>
        <Button type="submit" size="lg" className="w-full" disabled={busy || !code}>{busy ? "Checking…" : "Verify"}</Button>
        <div className="mt-4 flex justify-between text-sm">
          <Button type="button" variant="link" size="sm" className="h-auto p-0" onClick={() => { setRecovery(!recovery); setCode(""); setErr(""); }}>{recovery ? "Use authenticator code" : "Use a recovery code"}</Button>
          <Button type="button" variant="link" size="sm" className="h-auto p-0 text-muted-foreground" onClick={async () => { try { await send("/api/auth/logout"); } catch {} setStep("password"); setPassword(""); setCode(""); setErr(""); }}>Start over</Button>
        </div>
      </form>
    </AuthCard>
  );

  return (
    <AuthCard title="Sign in" subtitle="Welcome back. Use your QAForge account.">
      {status?.entra && <>
        <a href={`${API}/api/auth/entra/start`} className={buttonVariants({ size: "lg", className: "w-full" })}>Sign in with Microsoft</a>
        <div className="my-5 flex items-center gap-3 text-xs text-muted-foreground"><span className="h-px flex-1 bg-border" />or use a QAForge account<span className="h-px flex-1 bg-border" /></div>
      </>}
      <form onSubmit={submitPassword}>
        <FormError text={err} />
        <Field label="Username"><Input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} /></Field>
        <Field label="Password"><Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <Button type="submit" size="lg" variant={status?.entra ? "outline" : "default"} className="w-full" disabled={busy || !username || !password}>{busy ? "Signing in…" : "Continue"}</Button>
        <p className="text-xs text-muted-foreground mt-4">Forgot your password? Ask an admin to reset it{status?.sso_proxy || status?.entra ? ", or use your company single sign-on" : ""}.</p>
      </form>
    </AuthCard>
  );
}

export default function Page() { return <Suspense><Login /></Suspense>; }
