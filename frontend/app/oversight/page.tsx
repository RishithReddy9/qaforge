"use client";
import Link from "next/link";
import { Activity, ChartColumn, Gauge, Scale, Settings2, ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, PageHeader } from "../components/qf";
import { ReportDownloads } from "../components/ReportDownloads";
import { useMay } from "../lib/auth";
import { useLoad } from "../lib/useLoad";

const AREAS = [
  { href: "/safety", label: "Safety", icon: ShieldCheck, about: "Kill switch, budgets, red-team and guardrail activity." },
  { href: "/evals", label: "Evals", icon: Gauge, about: "Quality of the AI against its thresholds." },
  { href: "/governance", label: "Governance", icon: Scale, about: "Change approvals, release sign-off, access and the audit log." },
  { href: "/metrics", label: "Metrics", icon: ChartColumn, about: "Cost, usage and guardrail figures." },
  { href: "/metrics#observability", label: "Observability", icon: Activity, about: "Model calls, tool calls, latency and trace export.", adminOnly: true },
  { href: "/admin", label: "Operations", icon: Settings2, about: "Runs, traces, models, sync and knowledge." },
];

function Health() {
  const { data, error } = useLoad<any>("/api/health/details");
  const rows: any[] = [...(data?.connections || []), ...(data?.jobs || [])];
  return (
    <Card><CardHeader><CardTitle>System health</CardTitle></CardHeader><CardContent>
      {error ? <Empty>Health details are not available.</Empty> : !data ? <Empty>Loading…</Empty> : (
        <div className="space-y-3 text-sm">
          {data.problems?.map((p: string) => <div key={p} className="rounded-lg border border-rose/30 bg-rose-soft px-3 py-2 text-rose">{p}</div>)}
          <ul className="divide-y divide-border">
            {rows.map((r) => (
              <li key={r.name} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                <span><Badge variant={r.ok ? "teal" : "rose"}>{r.ok ? "ok" : "problem"}</Badge> <b className="ml-1">{r.name}</b></span>
                <span className="text-xs text-muted-foreground">{r.detail}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </CardContent></Card>
  );
}

export default function Oversight() {
  const admin = useMay("admin_actions");
  return (
    <div className="space-y-6">
      <PageHeader eyebrow="Admin" title="AI oversight" kicker="Is the AI safe, accurate, controlled and running?" />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {AREAS.filter((area) => admin || !area.adminOnly).map((a) => (
          <Link key={a.href} href={a.href} className="rounded-xl bg-card p-4 shadow-xs ring-1 ring-foreground/10 transition-all hover:-translate-y-0.5 hover:ring-ember/60">
            <a.icon className="size-5 text-primary" aria-hidden />
            <div className="mt-3 font-extrabold text-heading">{a.label}</div>
            <div className="mt-1 text-xs text-muted-foreground">{a.about}</div>
          </Link>
        ))}
      </div>
      {admin && <Health />}
      <ReportDownloads area="oversight" />
    </div>
  );
}
