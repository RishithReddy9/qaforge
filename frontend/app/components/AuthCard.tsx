"use client";
import { AlertCircle, Check } from "lucide-react";
import { ReactNode } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Label } from "@/components/ui/label";

/** Shared frame for Sign in, first-admin setup and MFA: ink panel with the promise on the left, the form on the right. */
export default function AuthCard({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="qf-sidebar hidden flex-col justify-between p-12 text-sidebar-foreground lg:flex">
        <div className="font-display text-3xl tracking-tight text-sidebar-accent-foreground"><span className="font-extralight">QA</span><span className="font-black">Forge</span><span className="text-ember">.</span></div>
        <div>
          <h2 className="max-w-md font-display text-5xl leading-[1.05] font-extralight text-sidebar-accent-foreground">From a Jira story to a safe release, with <em className="font-black text-ember not-italic">a person</em> approving every step that matters.</h2>
          <ul className="mt-8 space-y-2.5 text-sm text-sidebar-foreground/80">
            {["Tests generated from your stories", "Failures triaged and fixed with approval", "Releases scored before they reach production"].map((t) => (
              <li key={t} className="flex items-center gap-2.5"><Check className="size-4 text-ember" aria-hidden />{t}</li>
            ))}
          </ul>
        </div>
        <div className="font-mono text-[11px] uppercase tracking-[0.18em] text-sidebar-foreground/50">Sign-in is protected by multi-factor authentication</div>
      </div>
      <div className="flex items-center justify-center p-5 sm:p-10">
        <div className="qf-pop w-full max-w-sm">
          <div className="mb-8 font-display text-3xl tracking-tight text-heading lg:hidden"><span className="font-extralight">QA</span><span className="font-black">Forge</span><span className="text-ember">.</span></div>
          <h1 className="font-display text-4xl font-extralight tracking-tight">{title}</h1>
          {subtitle && <p className="mt-2 text-sm text-muted-foreground">{subtitle}</p>}
          <div className="mt-7">{children}</div>
        </div>
      </div>
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <div className="mb-4 grid gap-1.5">
      <Label className="flex-col items-stretch gap-1.5 text-xs font-semibold text-muted-foreground">{label}{children}</Label>
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </div>
  );
}

export function FormError({ text }: { text: string }) {
  return text ? (
    <Alert variant="destructive" className="mb-4 border-rose/30 bg-rose-soft">
      <AlertCircle aria-hidden /><AlertDescription className="text-rose">{text}</AlertDescription>
    </Alert>
  ) : null;
}
