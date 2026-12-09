"use client";
import { ReactNode } from "react";

export default function AuthCard({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div className="min-h-screen grid lg:grid-cols-2">
      <div className="hidden lg:flex flex-col justify-between bg-navy text-white p-12">
        <div className="text-2xl font-bold tracking-tight">QA<span className="text-[#26c2ae]">Forge</span></div>
        <div>
          <h2 className="text-3xl font-semibold leading-tight max-w-md">From Jira story to a safe release, with a person approving every step that matters.</h2>
          <ul className="mt-6 space-y-2 text-white/70 text-sm">
            <li>✓ Tests generated from your stories</li><li>✓ Failures triaged and fixed with approval</li><li>✓ Releases scored before they reach production</li>
          </ul>
        </div>
        <div className="text-xs text-white/40">Sign-in is protected by multi-factor authentication.</div>
      </div>
      <div className="flex items-center justify-center p-5 sm:p-10">
        <div className="w-full max-w-sm qf-pop">
          <div className="lg:hidden text-2xl font-bold tracking-tight text-navy mb-6">QA<span className="text-teal">Forge</span></div>
          <h1 className="font-semibold text-navy">{title}</h1>
          {subtitle && <p className="text-sm text-muted mt-1">{subtitle}</p>}
          <div className="mt-6">{children}</div>
        </div>
      </div>
    </div>
  );
}

export const inputCls = "w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink focus:border-indigo outline-none";
export const btnCls = "w-full rounded-lg bg-indigo text-white font-medium py-2.5 text-sm hover:opacity-90 disabled:opacity-50";

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <label className="block mb-4"><span className="block text-xs font-medium text-muted mb-1">{label}</span>{children}{hint && <span className="block text-xs text-muted mt-1">{hint}</span>}</label>;
}

export function FormError({ text }: { text: string }) {
  return text ? <div role="alert" className="mb-4 rounded-lg bg-rose-soft text-rose text-sm px-3 py-2">{text}</div> : null;
}
