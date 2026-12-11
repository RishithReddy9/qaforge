"use client";
// The test case library, grouped by the story each case came from. Manual cases are recorded here; automated ones fill
// in from CI.
import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { AutomateButton, AutomationBadge } from "../components/Automation";
import { Cycles } from "../components/Cycles";
import { Tabs } from "../components/Tabs";
import { Empty, ErrorNote, PageHeader, SkeletonRows, Stat } from "../components/qf";
import { TypeFilterBar } from "../components/TypeFilterBar";
import { fmtDate, send } from "../lib/api";
import { isNonFunctional, matchesType, TypeFilter } from "../lib/testTypes";
import { useToast } from "../lib/toast";
import { usePoll } from "../lib/usePoll";

const TONE: Record<string, "teal" | "rose" | "amber" | "gray"> = { passed: "teal", failed: "rose", blocked: "amber", not_run: "gray" };
const LABEL: Record<string, string> = { passed: "passed", failed: "failed", blocked: "blocked", not_run: "not run" };
const NO_STORY = "__none__";
const PAGE = 50;

export default function TestCases() {
  return (
    <div>
      <PageHeader title="Test cases" kicker="Every approved case, under the story it tests, and the test cycles for your releases." />
      <Tabs tabs={[
        { id: "library", label: "Library", render: () => <Library /> },
        { id: "cycles", label: "Test cycles", render: () => <Cycles /> },
      ]} />
    </div>
  );
}

function Library() {
  const { toast } = useToast();
  const router = useRouter();
  const { data, error, reload } = usePoll<any>("/api/tests", 10000, () => true);
  const [type, setType] = useState<TypeFilter>("all");
  const [result, setResult] = useState("all");
  const [priority, setPriority] = useState("all");
  const [execution, setExecution] = useState("all");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState("");
  const [toggled, setToggled] = useState<Record<string, boolean>>({});
  const [limits, setLimits] = useState<Record<string, number>>({});
  const [picked, setPicked] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSearch(new URLSearchParams(window.location.search).get("story") || ""); }, []);

  const reportBug = async (id: string) => {
    try {
      const r = await send(`/api/tests/${id}/bug`);
      router.push(`/runs/${r.run_id}`);
    } catch (e: any) { toast(e.message, "error"); }
  };
  const stillRight = async (id: string) => {
    try { await send(`/api/tests/${id}/reviewed`); await reload(); } catch (e: any) { toast(e.message, "error"); }
  };

  const [cycle, setCycle] = useState({ name: "", release: "" });
  const startCycle = async () => {
    setBusy(true);
    try {
      const r = await send("/api/cycles", { ...cycle, case_ids: picked });
      window.location.assign(`/tests?cycle=${r.id}#cycles`);
    } catch (e: any) { toast(e.message, "error"); setBusy(false); }
  };

  const record = async (ids: string[], status: string) => {
    if (status !== "passed" && note.trim().length < 5) {
      toast("Write what happened first: a failed or blocked result needs a note.", "error");
      return;
    }
    setBusy(true);
    try {
      await send("/api/tests/results", { case_ids: ids, status, notes: note });
      toast(`${ids.length} case${ids.length > 1 ? "s" : ""} marked ${status}.`, "success",
        status === "failed" && ids.length === 1 ? { label: "Report a bug", run: () => reportBug(ids[0]) } : undefined);
      setNote(""); setPicked([]);
      await reload();
    } catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };

  const all: any[] = data?.cases || [];
  const s = data?.summary;
  const words = search.trim().toLowerCase();
  const filtering = !!words || type !== "all" || result !== "all" || priority !== "all" || execution !== "all";
  const rows = all.filter((c) => matchesType(c, type) && (result === "all" || c.result === result) && (priority === "all" || c.priority === priority)
    && (execution === "all" || (execution === "manual" ? c.automation !== "automated" : c.automation === "automated"))
    && (!words || `${c.id} ${c.title} ${c.module} ${c.story?.key || ""} ${c.story?.title || ""}`.toLowerCase().includes(words)));

  // one group per story, stories in key order; cases that came from no story go last
  const groups = new Map<string, any[]>();
  for (const c of rows) {
    const key = c.story?.key || NO_STORY;
    groups.set(key, [...(groups.get(key) || []), c]);
  }
  const ordered = [...groups.entries()].sort(([a], [b]) => (a === NO_STORY ? 1 : b === NO_STORY ? -1 : a.localeCompare(b, undefined, { numeric: true })));

  const buttons = (ids: string[]) => (
    <>
      <Button size="sm" disabled={busy} onClick={() => record(ids, "passed")}>Passed</Button>
      <Button size="sm" variant="danger" disabled={busy} onClick={() => record(ids, "failed")}>Failed</Button>
      <Button size="sm" variant="outline" disabled={busy} onClick={() => record(ids, "blocked")}>Blocked</Button>
    </>
  );
  const automated = all.filter((c) => c.automation === "automated").length;

  return (
    <div className="space-y-5">
      <p className="text-sm text-muted-foreground">Automated cases fill in from CI; record the manual ones here.</p>
      <ErrorNote error={error} />
      {s && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="Passed" value={s.passed} tone="teal" hint={`of ${s.total}`} />
          <Stat label="Failed" value={s.failed} tone={s.failed ? "rose" : "teal"} />
          <Stat label="Blocked" value={s.blocked} tone={s.blocked ? "amber" : "teal"} />
          <Stat label="Not run" value={s.not_run} tone={s.not_run ? "amber" : "teal"} hint={`results expire after ${s.max_age_days} days`} />
          <Stat label="Automated" value={automated} hint={`${all.length - automated} manual`} />
          <Stat label="P1 holding the release" value={s.p1_failed.length + s.p1_not_run.length} tone={s.p1_failed.length + s.p1_not_run.length ? "rose" : "teal"} hint={`of ${s.p1_total} P1 cases`} />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <TypeFilterBar cases={all} value={type} onChange={setType} />
        <NativeSelect size="sm" aria-label="Filter by execution" value={execution} onChange={(e) => setExecution(e.target.value)}>
          <option value="all">Manual and automated</option>
          <option value="manual">Manual only</option>
          <option value="automated">Automated only</option>
        </NativeSelect>
        <NativeSelect size="sm" aria-label="Filter by result" value={result} onChange={(e) => setResult(e.target.value)}>
          <option value="all">Any result</option>
          {Object.entries(LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </NativeSelect>
        <NativeSelect size="sm" aria-label="Filter by priority" value={priority} onChange={(e) => setPriority(e.target.value)}>
          <option value="all">Any priority</option>
          {["P1", "P2", "P3"].map((p) => <option key={p}>{p}</option>)}
        </NativeSelect>
        <Input aria-label="Search test cases" className="min-w-44 flex-1" placeholder="Search story, id, title or module" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>

      {picked.length > 0 && (
        <div className="sticky top-16 z-10 flex flex-wrap items-center gap-2 rounded-lg border bg-muted px-3 py-2">
          <span className="text-sm font-semibold">{picked.length} selected</span>
          <Input aria-label="Note for the selected cases" className="min-w-44 flex-1 bg-card" placeholder="Note (required for failed or blocked)" value={note} onChange={(e) => setNote(e.target.value)} />
          {buttons(picked)}
          <Button size="sm" variant="ghost" onClick={() => setPicked([])}>Clear</Button>
          <div className="flex w-full flex-wrap items-center gap-2 border-t pt-2">
            <Input aria-label="Name of the test cycle" className="min-w-40 flex-1 bg-card" placeholder="Cycle name, e.g. Regression" value={cycle.name} onChange={(e) => setCycle({ ...cycle, name: e.target.value })} />
            <Input aria-label="Release" className="w-32 bg-card" placeholder="Release" value={cycle.release} onChange={(e) => setCycle({ ...cycle, release: e.target.value })} />
            <Button size="sm" variant="outline" disabled={busy || !cycle.name.trim()} onClick={startCycle}>Start a test cycle</Button>
          </div>
        </div>
      )}

      {!data ? <SkeletonRows rows={6} /> : !rows.length ? <Card><CardContent><Empty>{all.length ? "No case matches these filters." : "No test cases yet. Generate them from a story and approve them."}</Empty></CardContent></Card> : (
        ordered.map(([key, cases], index) => {
          const story = cases[0].story;
          const whole = all.filter((c) => (c.story?.key || NO_STORY) === key); // the header counts ignore the filters
          const isOpen = toggled[key] ?? (filtering || index === 0);
          const limit = limits[key] || PAGE;
          const visible = cases.slice(0, limit);
          const count = (r: string) => whole.filter((c) => c.result === r).length;
          const auto = whole.filter((c) => c.automation === "automated").length;
          const ids = visible.map((c) => c.case_id);
          return (
            <Card key={key}>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4">
                <button type="button" className="flex min-w-0 flex-1 basis-64 items-center gap-3 text-left" aria-expanded={isOpen} onClick={() => setToggled({ ...toggled, [key]: !isOpen })}>
                  <ChevronRight className={cn("size-4 shrink-0 transition-transform", isOpen && "rotate-90")} aria-hidden />
                  <span className="min-w-0">
                    <span className="block font-mono text-[11px] text-muted-foreground">{story ? story.key : "Library"}</span>
                    <span className="block font-display text-lg font-extrabold leading-snug text-heading">{story ? story.title : "Not linked to a story"}</span>
                  </span>
                </button>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge variant="navy">{whole.length} case{whole.length > 1 ? "s" : ""}</Badge>
                  {count("passed") > 0 && <Badge variant="teal">{count("passed")} passed</Badge>}
                  {count("failed") > 0 && <Badge variant="rose">{count("failed")} failed</Badge>}
                  {count("blocked") > 0 && <Badge variant="amber">{count("blocked")} blocked</Badge>}
                  {count("not_run") > 0 && <Badge variant="gray">{count("not_run")} not run</Badge>}
                  <Badge variant={auto ? "teal" : "gray"}>{auto} automated · {whole.length - auto} manual</Badge>
                </div>
                {story && (
                  <div className="flex flex-wrap items-center gap-2">
                    <Link href={`/stories/${story.key}`} className="text-sm font-semibold text-primary hover:underline">Open story</Link>
                    <AutomateButton storyKey={story.key} cases={whole} size="sm" />
                  </div>
                )}
              </div>
              {isOpen && (
                <CardContent>
                  <Table>
                    <TableHeader><TableRow>
                      <TableHead className="w-8">
                        <Checkbox aria-label={`Select all shown in ${story?.key || "library"}`} checked={ids.every((i) => picked.includes(i))}
                          onCheckedChange={(v) => setPicked((p) => (v === true ? [...new Set([...p, ...ids])] : p.filter((x) => !ids.includes(x))))} />
                      </TableHead>
                      <TableHead>Case</TableHead><TableHead>Title</TableHead><TableHead>Type</TableHead><TableHead>P</TableHead><TableHead>Execution</TableHead><TableHead>Result</TableHead><TableHead><span className="sr-only">Actions</span></TableHead>
                    </TableRow></TableHeader>
                    <TableBody>
                      {visible.map((c) => (
                        <Fragment key={c.case_id}>
                          <TableRow className="align-top">
                            <TableCell data-label="Select">
                              <Checkbox aria-label={`Select ${c.id}`} checked={picked.includes(c.case_id)}
                                onCheckedChange={(v) => setPicked((p) => (v === true ? [...p, c.case_id] : p.filter((x) => x !== c.case_id)))} />
                            </TableCell>
                            <TableCell data-label="Case" className="font-mono text-xs">{c.id}</TableCell>
                            <TableCell data-label="Title" className="max-w-md whitespace-normal text-sm">
                              <div>
                                <div className="text-heading">{c.title}</div>
                                {c.needs_review && <div className="my-1 flex flex-wrap items-center gap-2"><Badge variant="amber">{c.needs_review}</Badge>
                                  <Button size="sm" variant="outline" onClick={() => stillRight(c.case_id)}>Still correct</Button></div>}
                                <div className="break-words text-[11px] text-muted-foreground">{c.module || "no module"}{c.automated_tests.length > 0 && ` · ${c.automated_tests.join(", ")}`}</div>
                              </div>
                            </TableCell>
                            <TableCell data-label="Type"><Badge variant={isNonFunctional(c) ? "teal" : "indigo"}>{(c.technique || "functional").replace("_", " ")}</Badge></TableCell>
                            <TableCell data-label="Priority"><Badge variant={c.priority === "P1" ? "rose" : "gray"}>{c.priority}</Badge></TableCell>
                            <TableCell data-label="Execution"><AutomationBadge value={c.automation} /></TableCell>
                            <TableCell data-label="Result" className="whitespace-normal">
                              <Badge variant={TONE[c.result]}>{LABEL[c.result]}</Badge>
                              {c.last ? <div className="mt-1 text-[11px] text-muted-foreground">{c.stale ? "expired · " : ""}{c.last.by} · {fmtDate(c.last.at)}</div>
                                : c.automation === "automated" && <div className="mt-1 text-[11px] text-muted-foreground">waiting for CI</div>}
                            </TableCell>
                            <TableCell className="text-right">
                              <Button size="sm" variant="outline" aria-expanded={open === c.case_id} onClick={() => { setOpen(open === c.case_id ? "" : c.case_id); setNote(""); }}>
                                {open === c.case_id ? "Close" : c.automation === "automated" ? "View" : "Run"}
                              </Button>
                            </TableCell>
                          </TableRow>
                          {open === c.case_id && (
                            <TableRow>
                              <TableCell colSpan={8} className="whitespace-normal bg-muted/50">
                                <div className="max-w-3xl space-y-3 py-2 text-sm">
                                  {c.preconditions.length > 0 && <div><b className="text-heading">Before you start:</b> {c.preconditions.join("; ")}</div>}
                                  <div><b className="text-heading">Steps</b><ol className="list-decimal pl-5">{c.steps.map((step: string, i: number) => <li key={i}>{step}</li>)}</ol></div>
                                  <div><b className="text-heading">Expected:</b> {c.expected}</div>
                                  {c.last?.notes && <div className="text-xs text-muted-foreground">Last note: {c.last.notes}</div>}
                                  <Textarea aria-label="What happened" rows={2} maxLength={2000} placeholder="What happened? (required for failed or blocked)" value={note} onChange={(e) => setNote(e.target.value)} />
                                  <div className="flex flex-wrap gap-2">{buttons([c.case_id])}
                                    {c.last?.source === "manual" && c.last.status === "failed" && <Button size="sm" variant="outline" onClick={() => reportBug(c.case_id)}>Report a bug</Button>}</div>
                                </div>
                              </TableCell>
                            </TableRow>
                          )}
                        </Fragment>
                      ))}
                    </TableBody>
                  </Table>
                  {cases.length > limit && <Button className="mt-3" variant="outline" size="sm" onClick={() => setLimits({ ...limits, [key]: limit + PAGE })}>Show more ({cases.length - limit} left)</Button>}
                </CardContent>
              )}
            </Card>
          );
        })
      )}
    </div>
  );
}
