"use client";
// Cost, guardrails, evaluation and the Azure services. Observability is under Operations; security under Governance.
import { ArrowRight, Check, Minus } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/native-select";
import { cn } from "@/lib/utils";
import { MetricArea } from "../components/MetricArea";
import { ErrorNote, PageHeader, SkeletonRows, Stat } from "../components/qf";
import { Tabs, TabDef } from "../components/Tabs";
import { useMay } from "../lib/auth";
import { useLoad } from "../lib/useLoad";

const STATE: Record<string, { label: string; variant: "teal" | "indigo" | "gray" | "rose" }> = {
  on: { label: "On", variant: "teal" },
  ready: { label: "Configured, not in use", variant: "indigo" },
  off: { label: "Not set up", variant: "gray" },
  problem: { label: "Not responding", variant: "rose" },
};

function Overview({ areas, azure }: { areas: any[]; azure: any[] | null }) {
  const on = azure?.filter((s) => s.state === "on").length ?? 0;
  return (
    <div className="space-y-6">
      {areas.map((a) => (
        <section key={a.id} aria-label={a.label}>
          <div className="mb-2 flex items-baseline justify-between gap-3">
            <h2 className="font-display text-2xl font-extrabold text-heading">{a.label}</h2>
            <a href={`#${a.id}`} className="inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline">Details<ArrowRight className="size-3.5" aria-hidden /></a>
          </div>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {a.stats.slice(0, 4).map((s: any) => <Stat key={s.label} label={s.label} value={s.value} tone={s.tone} hint={s.hint} />)}
          </div>
        </section>
      ))}
      {azure && (
        <p className="text-sm">
          <a href="#azure" className="font-semibold text-primary hover:underline">Azure services: {on} of {azure.length} on</a>
        </p>
      )}
    </div>
  );
}

function Azure({ services }: { services: any[] }) {
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-muted-foreground">
        To turn a service on, create the resource in Azure, add the missing settings to <span className="font-mono">.env</span> and restart QAForge.
        Azure guardrails also need <span className="font-mono">GUARDRAIL_PROVIDER=both</span>. Only whether a setting exists is shown, never its value.
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        {services.map((s) => (
          <Card key={s.name}>
            <CardHeader className="flex flex-col items-start gap-2 text-left">
              <div className="flex w-full flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-[10px] uppercase tracking-widest text-muted-foreground">{s.area}</span>
                <Badge variant={STATE[s.state].variant}>{STATE[s.state].label}</Badge>
              </div>
              <CardTitle>{s.name}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-sm text-muted-foreground">{s.does}</p>
              <p className="text-sm">{s.activity}</p>
              <ul className="flex flex-wrap gap-1.5" aria-label="Settings">
                {s.settings.map((k: any) => (
                  <li key={k.key} className={cn("inline-flex max-w-full items-center gap-1 rounded-md border px-2 py-1 font-mono text-[10px]", k.set ? "border-teal/30 bg-teal-soft text-teal" : "text-muted-foreground")}>
                    {k.set ? <Check className="size-3 shrink-0" aria-hidden /> : <Minus className="size-3 shrink-0" aria-hidden />}
                    <span className="break-all">{k.key}</span><span className="sr-only">{k.set ? "set" : "not set"}</span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}

export default function MetricsPage() {
  const [days, setDays] = useState(30);
  const [all, setAll] = useState(false);
  const admin = useMay("admin_actions");
  const { data, error } = useLoad<any>(`/api/reports/metrics?days=${days}${all ? "&all=true" : ""}`, [days, all]);
  const tabs: TabDef[] = data ? [
    { id: "overview", label: "Overview", render: () => <Overview areas={data.areas} azure={data.azure} /> },
    ...data.areas.map((a: any) => ({ id: a.id, label: a.label, render: () => <MetricArea a={a} /> })),
    ...(data.azure ? [{ id: "azure", label: "Azure services", render: () => <Azure services={data.azure} /> }] : []),
  ] : [];
  return (
    <div>
      <PageHeader eyebrow="AI oversight · Metrics" title="Metrics" kicker="What the AI costs, what the guardrails stopped, and how well it scores.">
        {admin && <NativeSelect aria-label="Workspaces" value={all ? "all" : "one"} onChange={(e) => setAll(e.target.value === "all")}>
          <option value="one">This workspace</option>
          <option value="all">All workspaces</option>
        </NativeSelect>}
        <NativeSelect aria-label="Period" value={String(days)} onChange={(e) => setDays(Number(e.target.value))}>
          <option value="7">Last 7 days</option>
          <option value="30">Last 30 days</option>
          <option value="90">Last 90 days</option>
        </NativeSelect>
      </PageHeader>
      <ErrorNote error={error} />
      {!data ? !error && <SkeletonRows rows={8} /> : <Tabs tabs={tabs} />}
    </div>
  );
}
