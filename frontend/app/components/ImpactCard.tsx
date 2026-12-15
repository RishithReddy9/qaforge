"use client";
// The impact of one change, from the facts stored with its check (gate/analyzer.py + scripts/qaforge_gate.py).
// It is advice about where to look, never test evidence: a large blast radius means "review carefully", not "broken".
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { BadgeTone } from "./qf";

type ChangedFile = { path: string; kind?: string[]; status?: string; added?: number; deleted?: number };
type Factor = { id: string; name: string; penalty: number; max: number; detail: string; evidence?: string[]; impact?: boolean; measured?: boolean };

const LEVEL_TONE: Record<string, BadgeTone> = { minimal: "teal", moderate: "amber", high: "rose" };

export function impactTone(level?: string): BadgeTone {
  return LEVEL_TONE[level || ""] || "gray";
}

/** A list that shows the first few items and lets the reader open the rest. */
function ShortList({ items, limit = 8, mono = true }: { items: string[]; limit?: number; mono?: boolean }) {
  const [all, setAll] = useState(false);
  if (!items.length) return null;
  const shown = all ? items : items.slice(0, limit);
  return (
    <div>
      <ul className={`mt-1 space-y-0.5 pl-5 list-disc ${mono ? "font-mono text-xs" : "text-sm"}`}>
        {shown.map((x) => <li key={x} className="break-all">{x}</li>)}
      </ul>
      {items.length > limit && (
        <Button size="sm" variant="ghost" className="mt-1" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${items.length}`}
        </Button>
      )}
    </div>
  );
}

export function ImpactCard({ run, threshold }: { run: any; threshold?: number }) {
  const a = run?.assessment || {};
  const facts = run?.facts || {};
  const graph = facts.graph || {};
  const files: ChangedFile[] = facts.files || [];
  const factors: Factor[] = a.factors || [];
  const level: string = run?.impact_level || a.impact_level || "";
  const points: number = a.impact_penalty ?? run?.impact_penalty ?? 0;

  const direct: Record<string, string[]> = a.direct_modules || {};
  const indirect: Record<string, string[]> = a.indirect_modules || {};
  const critical = new Set(factors.find((f) => f.id === "critical")?.evidence || []);
  const coverage = factors.find((f) => f.id === "coverage");

  const dependents: string[] = graph.dependents || [];
  const sourceTotal: number = graph.source_files || 0;
  const share = sourceTotal ? Math.round((100 * dependents.length) / sourceTotal) : null;
  const unsupported: string[] = graph.unsupported_languages || [];

  // changed files grouped by module; files in no module, and non-source files, get their own groups
  const moduleOf = new Map<string, string>();
  Object.entries(direct).forEach(([m, paths]) => paths.forEach((p) => moduleOf.set(p, m)));
  const groups = new Map<string, ChangedFile[]>();
  files.forEach((f) => {
    const isSource = (f.kind || []).includes("source");
    const key = moduleOf.get(f.path) || (isSource ? "Not in the module map" : "Tests, configuration and other files");
    groups.set(key, [...(groups.get(key) || []), f]);
  });
  const cochange: { file: string; partner: string; confidence: number }[] = facts.cochange || [];
  const impactFactors = factors.filter((f) => f.impact);

  return (
    <Card data-tour="gate-impact">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Impact of this change
          <Badge variant={impactTone(level)}>{level ? `${level} impact` : "impact unknown"}</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-5 text-sm">
        <p className="text-muted-foreground">
          {points} impact point{points === 1 ? "" : "s"}
          {threshold != null && <> · minimal up to {threshold}, moderate up to {Math.round(2.5 * threshold)}, high above</>}
          . Advice about where to look, separate from CI test results.
        </p>

        <section>
          <div className="font-extrabold text-heading">Blast radius</div>
          {graph.supported === false ? (
            <p className="text-muted-foreground">The dependency graph is not available for this repository, so the reach of the change is unknown.</p>
          ) : (
            <p>
              <b className="font-extrabold">{dependents.length}</b> other source file{dependents.length === 1 ? "" : "s"} import the changed code, directly or indirectly
              {share != null && <> ({share}% of {sourceTotal} source files)</>}.
            </p>
          )}
          {unsupported.length > 0 && <p className="text-muted-foreground">Not traced for {unsupported.join(", ")} files.</p>}
          <ShortList items={dependents} />
          {(graph.dependent_tests || []).length > 0 && (
            <>
              <div className="mt-2 text-muted-foreground">Test files that import the changed code</div>
              <ShortList items={graph.dependent_tests} />
            </>
          )}
        </section>

        <section>
          <div className="font-extrabold text-heading">Modules affected</div>
          {Object.keys(direct).length + Object.keys(indirect).length === 0 ? (
            <p className="text-muted-foreground">No changed file belongs to a module in qaforge_map.yaml.</p>
          ) : (
            <div className="mt-1 flex flex-wrap gap-1.5">
              {Object.keys(direct).map((m) => (
                <Badge key={`d-${m}`} variant={critical.has(m) ? "rose" : "navy"}>{m} · changed{critical.has(m) ? " · critical" : ""}</Badge>
              ))}
              {Object.entries(indirect).map(([m, deps]) => (
                <Badge key={`i-${m}`} variant="gray">{m} · depends on it ({deps.length})</Badge>
              ))}
            </div>
          )}
        </section>

        <section>
          <div className="font-extrabold text-heading">Changed files</div>
          {files.length === 0 ? <p className="text-muted-foreground">No files changed.</p> : (
            <div className="mt-1 space-y-3">
              {[...groups.entries()].map(([group, list]) => (
                <div key={group}>
                  <div className="text-muted-foreground">{group}</div>
                  <ul className="mt-0.5 space-y-0.5 pl-5 list-disc">
                    {list.map((f) => (
                      <li key={f.path} className="break-all">
                        <span className="font-mono text-xs">{f.path}</span>{" "}
                        <span className="text-xs text-muted-foreground">
                          {(f.kind || []).join(", ")}{f.status && f.status !== "modified" ? ` · ${f.status}` : ""} · +{f.added ?? 0} / -{f.deleted ?? 0}
                        </span>
                        {critical.has(f.path) && <Badge variant="rose" className="ml-1.5">critical</Badge>}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </section>

        {cochange.length > 0 && (
          <section>
            <div className="font-extrabold text-heading">Usually changed together, missing here</div>
            <ShortList items={cochange.map((c) => `${c.partner} (with ${c.file}, ${Math.round(c.confidence * 100)}% of past commits)`)} mono={false} />
          </section>
        )}

        {coverage && (
          <section>
            <div className="font-extrabold text-heading">
              Test coverage of the changed code <Badge variant="gray">{coverage.measured ? "measured by CI" : "estimated"}</Badge>
            </div>
            <p className="mt-1">{coverage.detail}</p>
          </section>
        )}

        {impactFactors.length > 0 && (
          <section>
            <div className="font-extrabold text-heading">How the impact points add up</div>
            <Table>
              <TableHeader><TableRow><TableHead>Factor</TableHead><TableHead>Points</TableHead><TableHead>Why</TableHead></TableRow></TableHeader>
              <TableBody>
                {impactFactors.map((f) => (
                  <TableRow key={f.id}>
                    <TableCell data-label="Factor" className="pr-3">{f.name}</TableCell>
                    <TableCell data-label="Points" className="pr-3 tabular-nums">{f.penalty} of {f.max}</TableCell>
                    <TableCell data-label="Why" className="text-muted-foreground">{f.detail}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </section>
        )}
      </CardContent>
    </Card>
  );
}
