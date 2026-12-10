"use client";
// How well the application is covered by test cases, functionally and non-functionally (approved cases only).
import { Download } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { API } from "../lib/api";
import { useLoad } from "../lib/useLoad";
import { Empty, Meter, SkeletonRows, Stat } from "./qf";

const pct = (part: number, whole: number) => (whole ? Math.round((100 * part) / whole) : 0);

export function TestCoverageReport() {
  const { data, error } = useLoad<any>("/api/reports/test-coverage");
  const [ws, setWs] = useState("");
  useEffect(() => { if (data) setWs(data.project); }, [data]);
  // a download link cannot send the workspace header, so it names the workspace
  const file = (ext: string) => `${API}/api/reports/test-coverage.${ext}?ws=${encodeURIComponent(ws)}`;
  const s = data?.summary;
  const most = Math.max(1, ...(data?.by_type || []).map((t: any) => t.cases));

  const group = (kind: string, title: string) => (
    <div>
      <div className="mb-3 font-mono text-[10px] uppercase tracking-widest text-muted-foreground">{title}</div>
      <div className="space-y-3">
        {data.by_type.filter((t: any) => t.kind === kind).map((t: any) => (
          <div key={t.type}>
            <div className="mb-1 flex justify-between gap-3 text-sm">
              <span className="font-semibold text-heading">{t.type}</span>
              <span className="font-mono text-xs text-muted-foreground">{t.cases ? `${t.cases} · ${t.passed} passed` : "no test case"}</span>
            </div>
            <Meter value={pct(t.cases, most)} tone={t.cases ? (t.failed ? "bad" : "ok") : "warn"} label={`${t.type}: ${t.cases} test cases`} />
          </div>
        ))}
      </div>
    </div>
  );

  return (
    <Card>
      <CardHeader>
        <CardTitle>Test coverage: functional and non-functional{ws ? ` · ${ws}` : ""}</CardTitle>
        {ws && (
          <CardAction className="flex gap-2">
            <a className={buttonVariants({ size: "sm", variant: "outline" })} href={file("html")} target="_blank" rel="noreferrer">View</a>
            <a className={cn(buttonVariants({ size: "sm" }), "gap-1.5")} href={file("pdf")}><Download className="size-4" aria-hidden />Export PDF</a>
          </CardAction>
        )}
      </CardHeader>
      <CardContent>
        {error ? <p className="text-sm text-rose">{error}</p> : !s ? <SkeletonRows rows={5} /> : !s.cases ? (
          <Empty>No approved test cases yet. Generate them from a story and approve them.</Empty>
        ) : (
          <div className="space-y-6">
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Functional cases" value={s.functional} tone="indigo" hint={`${s.functional_results.passed} passed · ${s.functional_results.not_run} not run`} />
              <Stat label="Non-functional cases" value={s.non_functional} tone="teal" hint={`${s.non_functional_results.passed} passed · ${s.non_functional_results.not_run} not run`} />
              <Stat label="Stories with tests" value={`${pct(s.stories_with_cases, s.stories)}%`} hint={`${s.stories_with_cases} of ${s.stories} stories`} />
              <Stat label="Acceptance criteria covered" value={`${pct(s.criteria_covered, s.criteria)}%`} hint={`${s.criteria_covered} of ${s.criteria}`} />
            </div>
            <div className="grid gap-8 md:grid-cols-2">
              {group("functional", "Functional")}
              {group("non-functional", "Non-functional")}
            </div>
            <Table><TableHeader><TableRow><TableHead>Story</TableHead><TableHead>Criteria covered</TableHead><TableHead>Functional</TableHead><TableHead>Non-functional</TableHead><TableHead>Passed</TableHead><TableHead>Missing non-functional types</TableHead></TableRow></TableHeader><TableBody>
              {data.stories.map((r: any) => (
                <TableRow key={r.story} className="align-top">
                  <TableCell data-label="Story" className="max-w-72 whitespace-normal"><span className="font-mono text-xs font-bold">{r.story}</span><div className="text-xs text-muted-foreground">{r.title}</div></TableCell>
                  <TableCell data-label="Criteria covered" className="font-mono text-xs">{r.criteria_covered}/{r.criteria}</TableCell>
                  <TableCell data-label="Functional" className="font-mono text-xs">{r.functional}</TableCell>
                  <TableCell data-label="Non-functional" className="font-mono text-xs">{r.non_functional}</TableCell>
                  <TableCell data-label="Passed" className="font-mono text-xs">{r.passed}/{r.cases}</TableCell>
                  <TableCell data-label="Missing" className="whitespace-normal">
                    {!r.cases ? <Badge variant="rose">no test cases</Badge> : r.missing_non_functional.length ? (
                      <div className="flex flex-wrap gap-1">{r.missing_non_functional.map((m: string) => <Badge key={m} variant="amber">{m}</Badge>)}</div>
                    ) : <Badge variant="teal">none</Badge>}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody></Table>
            <p className="text-xs text-muted-foreground">Counts approved test cases. &quot;Covered&quot; means a case exists; &quot;passed&quot; says it was run successfully. Code coverage from CI is on the Dashboard.</p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
