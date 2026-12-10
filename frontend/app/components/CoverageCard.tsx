"use client";
// Line coverage MEASURED by CI. QAForge never computes or estimates this number; the release gate labels its estimates separately.
import { Badge } from "@/components/ui/badge";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { fmtDate } from "../lib/api";
import { usePoll } from "../lib/usePoll";
import { Empty, Meter, SkeletonRows } from "./qf";

const tone = (pct: number) => (pct >= 80 ? "ok" : pct >= 60 ? "warn" : "bad");
const text = { ok: "text-teal", warn: "text-amber", bad: "text-rose" } as const;

export function CoverageCard() {
  const { data: c, error } = usePoll<any>("/api/code-coverage", 30000, () => true);
  return (
    <Card className="mb-8">
      <CardHeader>
        <CardTitle>Code coverage</CardTitle>
        {c?.measured && (
          <CardAction className="flex items-center gap-2">
            {c.demo && <Badge variant="amber">demo data</Badge>}
            <Badge variant="teal">measured by CI</Badge>
          </CardAction>
        )}
      </CardHeader>
      <CardContent>
        {error ? <p className="text-sm text-rose">{error}</p> : !c ? <SkeletonRows /> : !c.measured ? <Empty>{c.detail}</Empty> : (
          <div className="grid gap-8 lg:grid-cols-[auto_minmax(0,1fr)_minmax(0,1fr)]">
            <div>
              <div className={cn("font-display text-7xl font-extrabold leading-none tabular-nums", text[tone(c.overall.pct)])}>{Math.round(c.overall.pct)}<span className="text-2xl font-extralight">%</span></div>
              <div className="mt-2 text-xs text-muted-foreground">{c.overall.covered} of {c.overall.total} lines</div>
              <div className="mt-1 font-mono text-[11px] text-muted-foreground">{c.run_id} · {fmtDate(c.at)}</div>
            </div>
            <div className="space-y-3">
              <div className="font-mono text-[10px] uppercase tracking-widest text-muted-foreground">By module</div>
              {!c.modules.length && <p className="text-sm text-muted-foreground">No module map (qaforge_map.yaml) in this repository.</p>}
              {c.modules.map((m: any) => (
                <div key={m.name}>
                  <div className="mb-1 flex justify-between gap-3 text-sm"><span className="truncate font-semibold text-heading">{m.name}</span><span className="font-mono text-xs text-muted-foreground">{m.pct}%</span></div>
                  <Meter value={m.pct} tone={tone(m.pct)} label={`${m.name} coverage`} />
                </div>
              ))}
            </div>
            <div>
              <div className="mb-3 font-mono text-[10px] uppercase tracking-widest text-muted-foreground">Changed files not fully covered</div>
              {!c.uncovered_changed.length ? <p className="text-sm text-muted-foreground">{c.changed_files ? "Every changed source file is fully covered." : "No changed files found for this run."}</p> : (
                <ul className="space-y-1.5">
                  {c.uncovered_changed.slice(0, 8).map((u: any) => (
                    <li key={u.path} className="flex items-center justify-between gap-3 text-sm">
                      <code className="truncate text-xs">{u.path}</code>
                      {u.pct === null ? <Badge variant="rose">not in report</Badge> : <Badge variant={u.pct >= 80 ? "amber" : "rose"}>{u.pct}% · {u.missed} missed</Badge>}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
