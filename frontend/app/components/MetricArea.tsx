"use client";
// One area of metrics: headline numbers, charts, tables. Used by the Metrics page and Operations → Observability.
import { ChartCard } from "./MetricCharts";
import { Section } from "./DetailReport";
import { Stat } from "./qf";

export function MetricArea({ a }: { a: any }) {
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-xs text-muted-foreground">{a.scope && !a.note ? `${a.scope}.` : a.note}</p>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {a.stats.map((s: any) => <Stat key={s.label} label={s.label} value={s.value} tone={s.tone} hint={s.hint} />)}
      </div>
      {a.charts.length > 0 && <div className="grid gap-4 lg:grid-cols-2">{a.charts.map((c: any) => <ChartCard key={c.title} chart={c} />)}</div>}
      {a.tables.map((t: any) => <Section key={t.title} s={t} />)}
    </div>
  );
}
