"use client";
// Does the AI system pass its own checks, what does not, and what to do about each item.
import { ArrowRight, CheckCircle2, OctagonX, TriangleAlert } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Meter, Stat, Verdict } from "../qf";

const AREAS = ["Change control", "Access", "Data and safety", "Quality evidence"];

export function Overview({ data }: { data: any }) {
  const r = data.readiness, s = data.stats;
  const failing = r.checks.filter((c: any) => !c.passed).sort((a: any, b: any) => Number(a.severity !== "blocker") - Number(b.severity !== "blocker"));
  return (
    <div className="space-y-5">
      <Verdict tone={r.ready ? (r.warnings.length ? "warn" : "ok") : "bad"} word={r.ready ? "Ready" : "Not ready"}
        aside={<><Stat label="Blockers" value={r.blockers.length} tone={r.blockers.length ? "rose" : "teal"} />
          <Stat label="Warnings" value={r.warnings.length} tone={r.warnings.length ? "amber" : "teal"} />
          <Stat label="Checks passing" value={`${s.passed}/${s.checks}`} /></>}>
        The AI system {r.ready ? "passes its checks" : "does not pass its checks"} in the <b>{r.environment}</b> environment.
      </Verdict>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <a href="#changes" className="group block"><Stat label="Changes to review" value={s.pending_changes} tone={s.pending_changes ? "amber" : "teal"} hint="prompts, models, policy" /></a>
        <Stat label="Approvals waiting" value={s.approvals_waiting} tone={s.approvals_waiting ? "amber" : "teal"} hint={`in ${s.workspace}`} />
        <a href="#audit" className="group block"><Stat label="Audit log" value={s.audit_ok ? "Intact" : "Tampered"} tone={s.audit_ok ? "teal" : "rose"} hint={`${s.audit_events} events`} /></a>
        <a href="#access" className="group block"><Stat label="Failed sign-ins" value={s.failed_sign_ins} tone={s.failed_sign_ins ? "amber" : "teal"} hint={`last ${s.days} days`} /></a>
        <Stat label="Lockouts" value={s.lockouts} tone={s.lockouts ? "amber" : "teal"} hint={`last ${s.days} days`} />
        <a href="#audit" className="group block"><Stat label="Role violations" value={s.role_violations} tone={s.role_violations ? "amber" : "teal"} hint="refused, or would be" /></a>
      </div>

      <Card><CardHeader><CardTitle>{failing.length ? `What to fix (${failing.length})` : "Nothing to fix"}</CardTitle></CardHeader><CardContent>
        {!failing.length ? <p className="flex items-center gap-2 text-sm"><CheckCircle2 className="size-4 text-teal" aria-hidden />Every check passes.</p> : (
          <ul className="divide-y divide-border">
            {failing.map((c: any) => {
              const blocker = c.severity === "blocker";
              return (
                <li key={c.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 py-3 first:pt-0 last:pb-0">
                  {blocker ? <OctagonX className="mt-0.5 size-5 shrink-0 text-rose" aria-hidden /> : <TriangleAlert className="mt-0.5 size-5 shrink-0 text-amber" aria-hidden />}
                  <div className="min-w-0 flex-1 basis-64">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-heading">{c.title}</span>
                      <Badge variant={blocker ? "rose" : "amber"}>{blocker ? "blocker" : "warning"}</Badge>
                      <Badge variant="gray">{c.area}</Badge>
                    </div>
                    <p className="mt-0.5 break-words text-xs text-muted-foreground">{c.detail}</p>
                    <p className="mt-1 text-sm">{c.fix}</p>
                  </div>
                  {c.href && <a href={c.href} className="inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline">Fix it<ArrowRight className="size-3.5" aria-hidden /></a>}
                </li>
              );
            })}
          </ul>
        )}
      </CardContent></Card>

      <div className="grid gap-4 sm:grid-cols-2">
        {AREAS.map((area) => {
          const checks = r.checks.filter((c: any) => c.area === area);
          const ok = checks.filter((c: any) => c.passed).length;
          return (
            <Card key={area}><CardHeader><CardTitle>{area}</CardTitle></CardHeader><CardContent className="space-y-2">
              <div className="flex items-center gap-3">
                <Meter value={checks.length ? (100 * ok) / checks.length : 0} tone={ok === checks.length ? "ok" : "warn"} label={`${area}: ${ok} of ${checks.length} checks pass`} className="flex-1" />
                <span className="font-mono text-xs">{ok}/{checks.length}</span>
              </div>
              <ul className="space-y-1 text-sm">
                {checks.map((c: any) => (
                  <li key={c.id} className="flex items-start gap-2">
                    {c.passed ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-teal" aria-hidden /> : <OctagonX className={`mt-0.5 size-4 shrink-0 ${c.severity === "blocker" ? "text-rose" : "text-amber"}`} aria-hidden />}
                    <span>{c.title}<span className="sr-only">{c.passed ? " passes" : " fails"}</span></span>
                  </li>
                ))}
              </ul>
            </CardContent></Card>
          );
        })}
      </div>
    </div>
  );
}
