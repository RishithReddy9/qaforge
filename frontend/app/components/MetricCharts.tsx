"use client";
// The two chart forms the Metrics page needs. Each shows one measure, so one colour and no legend:
// DayBars for change over time, BarList for "which is biggest". Both are SVG with attributes only (no inline styles).
import { useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { Empty } from "./qf";

export type Chart = { title: string; kind: "days" | "bars"; unit: "usd" | "count" | "ms" | "percent"; data: { label: string; value: number }[]; empty: string };

export function format(v: number, unit: Chart["unit"]): string {
  if (unit === "usd") {
    if (v === 0) return "$0.00";
    if (v < 0.000001) return "<$0.000001";
    return "$" + v.toFixed(v >= 1 ? 2 : v >= 0.0001 ? 4 : 6);
  }
  if (unit === "ms") return v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`;
  if (unit === "percent") return `${Math.round(v)}%`;
  return Math.round(v).toLocaleString();
}

const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function DayBars({ chart }: { chart: Chart }) {
  const [at, setAt] = useState<number | null>(null);
  const { data, unit } = chart;
  const max = Math.max(...data.map((d) => d.value));
  const total = data.reduce((n, d) => n + d.value, 0);
  const W = 600, H = 120, step = W / data.length, bar = Math.max(1.5, step - 2);
  const shown = at === null ? null : data[at];
  return (
    <div>
      <div className="mb-2 flex items-baseline justify-between gap-3 text-xs text-muted-foreground" aria-live="polite">
        <span>{shown ? day(shown.label) : `Highest day ${format(max, unit)}`}</span>
        <span className="font-mono font-medium text-foreground">{shown ? format(shown.value, unit) : `${format(total, unit)} in total`}</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="block h-32 w-full" role="img"
        aria-label={`${chart.title}: ${format(total, unit)} over ${data.length} days, highest day ${format(max, unit)}`} onMouseLeave={() => setAt(null)}>
        <line x1="0" x2={W} y1={H - 0.5} y2={H - 0.5} className="stroke-border" strokeWidth="1" vectorEffect="non-scaling-stroke" />
        {data.map((d, i) => {
          const h = d.value ? Math.max(3, (d.value / max) * (H - 6)) : 0;
          return (
            <g key={d.label} onMouseEnter={() => setAt(i)}>
              {/* the hit area is the whole column, so short bars are as easy to point at as tall ones */}
              <rect x={i * step} y="0" width={step} height={H} className={at === i ? "fill-muted" : "fill-transparent"} />
              <rect x={i * step + (step - bar) / 2} y={H - h} width={bar} height={h} className="fill-primary" />
            </g>
          );
        })}
      </svg>
      <div className="mt-1 flex justify-between font-mono text-[10px] text-muted-foreground">
        <span>{day(data[0].label)}</span><span>{day(data[data.length - 1].label)}</span>
      </div>
      <details className="mt-2 text-xs">
        <summary className="cursor-pointer text-muted-foreground">Show the numbers</summary>
        <ul className="mt-2 max-h-40 space-y-1 overflow-auto">
          {data.filter((d) => d.value).reverse().map((d) => <li key={d.label} className="flex justify-between gap-3"><span>{day(d.label)}</span><span className="font-mono">{format(d.value, unit)}</span></li>)}
        </ul>
      </details>
    </div>
  );
}

function BarList({ chart }: { chart: Chart }) {
  const max = chart.unit === "percent" ? 100 : Math.max(...chart.data.map((d) => d.value));
  return (
    <ul className="space-y-2.5">
      {chart.data.map((d) => (
        <li key={d.label}>
          <div className="flex items-baseline justify-between gap-3 text-xs">
            <span className="min-w-0 truncate" title={d.label}>{d.label.replace(/_/g, " ")}</span>
            <span className="shrink-0 font-mono font-medium tabular-nums">{format(d.value, chart.unit)}</span>
          </div>
          <svg viewBox="0 0 100 6" preserveAspectRatio="none" className="mt-1 block h-1.5 w-full" aria-hidden>
            <rect width="100" height="6" className="fill-muted" />
            <rect width={max ? Math.max(0.8, (d.value / max) * 100) : 0} height="6" className="fill-primary" />
          </svg>
        </li>
      ))}
    </ul>
  );
}

export function ChartCard({ chart, className }: { chart: Chart; className?: string }) {
  const nothing = !chart.data.length || !chart.data.some((d) => d.value) && chart.unit !== "percent";
  return (
    <Card className={cn(chart.kind === "days" && "lg:col-span-2", className)}>
      <CardHeader><CardTitle>{chart.title}</CardTitle></CardHeader>
      <CardContent>{nothing ? <Empty>{chart.empty}</Empty> : chart.kind === "days" ? <DayBars chart={chart} /> : <BarList chart={chart} />}</CardContent>
    </Card>
  );
}
