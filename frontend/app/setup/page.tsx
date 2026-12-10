"use client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { send, ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import AuthCard, { Field, FormError } from "../components/AuthCard";
import MfaEnroll from "../components/MfaEnroll";

export default function Setup() {
  const { status, refresh } = useAuth();
  const router = useRouter();
  const [f, setF] = useState({ username: "", display_name: "", password: "", confirm: "", setup_token: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState<"form" | "mfa">("form");
  const min = status?.password_min_length ?? 12;

  if (status && !status.needs_setup && stage === "form") return <AuthCard title="Already set up" subtitle="An administrator account exists."><Button size="lg" className="w-full" onClick={() => router.replace("/login")}>Go to sign in</Button></AuthCard>;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr("");
    if (f.password !== f.confirm) { setErr("The passwords do not match."); return; }
    setBusy(true);
    try {
      const r = await send("/api/auth/setup", { username: f.username, display_name: f.display_name || f.username, password: f.password, token: f.setup_token });
      if (r.stage === "mfa_enroll") setStage("mfa"); else { await refresh(); router.replace("/"); }
    } catch (e: any) { setErr(e instanceof ApiError ? e.message : "Can't reach the QAForge API."); } finally { setBusy(false); }
  };

  if (stage === "mfa") return <AuthCard title="Secure your admin account" subtitle="Set up two-step verification before you continue."><MfaEnroll onDone={async () => { await refresh(); router.replace("/"); }} /></AuthCard>;
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <AuthCard title="Create the first admin" subtitle="Done once. This account can then create everyone else.">
      <form onSubmit={submit}>
        <FormError text={err} />
        <Field label="Username"><Input autoFocus autoComplete="username" value={f.username} onChange={set("username")} /></Field>
        <Field label="Display name (optional)"><Input value={f.display_name} onChange={set("display_name")} /></Field>
        <Field label="Password" hint={`At least ${min} characters. Avoid common words.`}><Input type="password" autoComplete="new-password" value={f.password} onChange={set("password")} /></Field>
        <Field label="Confirm password"><Input type="password" autoComplete="new-password" value={f.confirm} onChange={set("confirm")} /></Field>
        {status?.setup_requires_token && <Field label="Setup token" hint="From QAFORGE_BOOTSTRAP_TOKEN in the server's .env."><Input type="password" value={f.setup_token} onChange={set("setup_token")} /></Field>}
        <Button type="submit" size="lg" className="w-full" disabled={busy || !f.username || f.password.length < min}>{busy ? "Creating…" : "Create admin"}</Button>
      </form>
    </AuthCard>
  );
}
