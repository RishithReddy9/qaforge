"use client";
// One view for every detailed report: headline numbers, optional trend lines, tables, and Export PDF.
import { Download } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { API, fmtDate } from "../lib/api";
import { useLoad } from "../lib/useLoad";
import { Empty, SkeletonRows, Sparkline, Stat } from "./qf";

const SHOWN = 50;
const flag = (v: unknown) => (v === "FAIL" || v === "FAILED" || v === "WORSE" || v === "NO TEST CASE" ? "text-rose font-bold" : v === "PASS" ? "text-teal font-bold" : "");

export function Section({ s }: { s: any }) {
  const [all, setAll] = useState(false);
  const rows = all ? s.rows : s.rows.slice(0, SHOWN);
  return (
    <Card>
      <CardHeader><CardTitle>{s.title}</CardTitle></CardHeader>
      <CardContent>
        {s.note && <p className="mb-3 text-sm text-muted-foreground">{s.note}</p>}
        {s.rows.length > 0 && (
          <Table>
            <TableHeader><TableRow>{s.headers.map((h: string) => <TableHead key={h}>{h}</TableHead>)}</TableRow></TableHeader>
            <TableBody>
              {rows.map((row: any[], i: number) => (
                <TableRow key={i} className="align-top">
                  {row.map((cell, j) => <TableCell key={j} data-label={s.headers[j]} className={cn("max-w-96 whitespace-normal break-words text-xs", flag(cell))}>{String(cell)}</TableCell>)}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        {s.rows.length > SHOWN && !all && <Button size="sm" variant="outline" className="mt-3" onClick={() => setAll(true)}>Show all {s.rows.length} rows</Button>}
      </CardContent>
    </Card>
  );
}

export function DetailReport({ name }: { name: string }) {
  const [pick, setPick] = useState<{ param: string; value: string } | null>(null);
  const query = pick?.value ? `${pick.param}=${encodeURIComponent(pick.value)}` : "";
  const path = `/api/reports/detail/${name}${query ? `?${query}` : ""}`;
  const { data: r, error } = useLoad<any>(path, [path]);
  // a download link cannot send the workspace header, so it names the workspace
  const file = (ext: string) => {
    const params = [r?.workspace ? `ws=${encodeURIComponent(r.workspace)}` : "", query].filter(Boolean).join("&");
    return `${API}/api/reports/detail/${name}.${ext}${params ? `?${params}` : ""}`;
  };

  if (error) return <Card><CardContent><p className="text-sm text-rose">{error}</p></CardContent></Card>;
  if (!r) return <Card><CardContent><SkeletonRows rows={6} /></CardContent></Card>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="font-display text-2xl font-extrabold text-heading">{r.title}</h2>
          <p className="mt-1 max-w-2xl text-xs text-muted-foreground">Generated {fmtDate(r.generated_at)}. {r.note}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {r.options && (
            <NativeSelect aria-label={r.options.label} value={pick?.value || ""} onChange={(e) => setPick({ param: r.options.param, value: e.target.value })}>
              <option value="">{r.options.all}</option>
              {r.options.values.map((o: any) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </NativeSelect>
          )}
          <a className={buttonVariants({ variant: "outline" })} href={file("html")} target="_blank" rel="noreferrer">View</a>
          <a className={cn(buttonVariants(), "gap-1.5")} href={file("pdf")}><Download className="size-4" aria-hidden />Export PDF</a>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {r.stats.map((s: any) => <Stat key={s.label} label={s.label} value={s.value} tone={s.tone} hint={s.hint} />)}
      </div>
      {r.trends && (
        <Card>
          <CardHeader><CardTitle>Trend of each metric</CardTitle></CardHeader>
          <CardContent>
            {!r.trends.length ? <Empty>No eval has been run yet.</Empty> : (
              <ul className="grid gap-x-8 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
                {r.trends.map((t: any) => (
                  <li key={t.label} className="flex items-center justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate font-mono text-[11px]" title={t.label}>{t.label}</div>
                      <Badge variant={t.direction === "worse" ? "rose" : t.passed ? "teal" : "amber"}>{t.direction === "worse" ? "getting worse" : t.passed ? "passing" : "below threshold"}</Badge>
                    </div>
                    <Sparkline values={t.values} threshold={t.threshold} tone={t.passed ? (t.direction === "worse" ? "warn" : "ok") : "bad"} label={`${t.label}: ${t.values.join(", ")}`} />
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      )}
      {r.sections.map((s: any) => <Section key={`${path}:${s.title}`} s={s} />)}
    </div>
  );
}
