"use client";
// One release at a glance: its test cycles, what did not pass, sign-offs and open P1 bugs.
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorNote, SkeletonRows } from "../components/qf";
import { useLoad } from "../lib/useLoad";

const TONE: Record<string, "teal" | "rose" | "amber" | "gray"> = { passed: "teal", failed: "rose", blocked: "amber", not_run: "gray" };

export function Releases() {
  const { data, error } = useLoad<any[]>("/api/gate/releases");
  if (error) return <ErrorNote error={error} />;
  if (!data) return <SkeletonRows rows={4} />;
  if (!data.length) return <Card><CardContent><Empty>No release yet. Start a test cycle on the Test cases page and name the release.</Empty></CardContent></Card>;
  return (
    <div className="space-y-5">
      {data.map((r) => (
        <Card key={r.release}>
          <CardHeader><CardTitle className="flex flex-wrap items-center gap-2">Release {r.release}
            <Badge variant={r.warnings.length ? "amber" : "teal"}>{r.warnings.length ? `${r.warnings.length} warning${r.warnings.length > 1 ? "s" : ""}` : "No warnings"}</Badge>
          </CardTitle></CardHeader>
          <CardContent className="space-y-4 text-sm">
            {r.warnings.length > 0 && <ul className="list-disc pl-5">{r.warnings.map((w: string) => <li key={w}>{w}</li>)}</ul>}
            <ul className="space-y-1.5">
              {r.cycles.map((c: any) => (
                <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2">
                  <Link className="font-semibold text-primary hover:underline" href={`/tests?cycle=${c.id}#cycles`}>{c.name}</Link>
                  <span className="flex flex-wrap items-center gap-1.5">
                    {Object.entries(c.counts as Record<string, number>).filter(([, n]) => n > 0).map(([k, n]) => <Badge key={k} variant={TONE[k]}>{n} {k.replace("_", " ")}</Badge>)}
                    <Badge variant={c.signed_at ? "navy" : "gray"}>{c.signed_at ? `signed off by ${c.signed_by}` : "not signed off"}</Badge>
                  </span>
                </li>
              ))}
            </ul>
            {r.not_passed.length > 0 && (
              <details><summary className="cursor-pointer font-semibold text-heading">Cases that did not pass ({r.not_passed.length})</summary>
                <ul className="mt-2 space-y-1">{r.not_passed.map((x: any) => <li key={`${x.cycle}-${x.id}`} className="wrap-anywhere"><Badge variant={TONE[x.result]}>{x.result.replace("_", " ")}</Badge> {x.id} {x.title} <span className="text-muted-foreground">· {x.cycle}{x.notes ? ` · ${x.notes}` : ""}</span></li>)}</ul>
              </details>
            )}
            {r.open_p1.length > 0 && <div><b className="text-heading">Open P1 bugs:</b> {r.open_p1.map((d: any) => `${d.key} ${d.title}`).join("; ")}</div>}
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
