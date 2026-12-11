"use client";
// Operations → Observability: is the Azure export working, and how the models and tools are behaving.
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/native-select";
import { send } from "../../lib/api";
import { useMay } from "../../lib/auth";
import { useLoad } from "../../lib/useLoad";
import { MetricArea } from "../MetricArea";
import { ErrorNote, SkeletonRows } from "../qf";

const STATE: Record<string, { label: string; variant: "teal" | "indigo" | "gray" | "rose" }> = {
  on: { label: "Sending traces", variant: "teal" },
  ready: { label: "Configured", variant: "indigo" },
  off: { label: "Not set up", variant: "gray" },
  problem: { label: "Not working", variant: "rose" },
};

export function ObservabilityPanel() {
  const [days, setDays] = useState(7);
  const [all, setAll] = useState(false);
  const { data, error } = useLoad<any>(`/api/admin/observability?days=${days}${all ? "&all=true" : ""}`, [days, all]);
  const admin = useMay("admin_actions");
  const [result, setResult] = useState<{ ok: boolean; detail: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const test = async () => {
    setBusy(true); setResult(null);
    try { setResult(await send("/api/admin/observability/test", {})); } catch (e: any) { setResult({ ok: false, detail: e.message }); }
    setBusy(false);
  };
  if (!data) return error ? <ErrorNote error={error} /> : <SkeletonRows rows={8} />;
  const az = data.azure;
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <CardTitle>Azure Application Insights</CardTitle>
          {admin && <CardAction><Button size="sm" onClick={test} disabled={busy}>{busy ? "Sending…" : "Send a test trace"}</Button></CardAction>}
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <div className="flex flex-wrap items-center gap-2"><Badge variant={STATE[az.state].variant}>{STATE[az.state].label}</Badge><span className="text-muted-foreground">{az.does}</span></div>
          {az.state === "off" && <p>Create an Application Insights resource in Azure, copy its connection string into <span className="font-mono">APPLICATIONINSIGHTS_CONNECTION_STRING</span> in <span className="font-mono">.env</span>, and restart QAForge.</p>}
          {az.state !== "off" && <p>{az.activity}</p>}
          {result && <p role="status" className={`rounded-lg px-3 py-2 ${result.ok ? "bg-teal-soft text-teal" : "bg-rose-soft text-rose"}`}>{result.detail}</p>}
        </CardContent>
      </Card>
      <div className="flex flex-wrap justify-end gap-2">
        {admin && <NativeSelect size="sm" aria-label="Workspaces" value={all ? "all" : "one"} onChange={(e) => setAll(e.target.value === "all")}>
          <option value="one">This workspace</option><option value="all">All workspaces</option>
        </NativeSelect>}
        <NativeSelect size="sm" aria-label="Period" value={String(days)} onChange={(e) => setDays(Number(e.target.value))}>
          <option value="1">Last 24 hours</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option>
        </NativeSelect>
      </div>
      <MetricArea a={data.area} />
    </div>
  );
}
