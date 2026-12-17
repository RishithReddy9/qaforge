"use client";
// How a test case gets executed (Manual / Automated), and the button that starts automation for a story.
import { Bot, Hand, Hourglass } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useContext, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { NativeSelect } from "@/components/ui/native-select";
import { Label } from "@/components/ui/label";
import { currentUser, get, send } from "../lib/api";
import { ActiveRuns } from "../lib/runs";
import { useToast } from "../lib/toast";

const MAX = 40; // per run; the server writes them in batches of CHUNK and shows them in one review
const CHUNK = 6;
type Target = { id: string; label: string; kind: string; language: string; directory: string };

export function AutomationBadge({ value }: { value: string }) {
  if (value === "automated") return <Badge variant="teal" className="gap-1"><Bot className="size-3" aria-hidden />Automated</Badge>;
  if (value === "awaiting_approval") return <Badge variant="amber" className="gap-1"><Hourglass className="size-3" aria-hidden />Script in review</Badge>;
  return <Badge variant="gray" className="gap-1"><Hand className="size-3" aria-hidden />Manual</Badge>;
}

/** `cases` are the published cases of one story. */
export function AutomateButton({ storyKey, cases, size = "default" }: { storyKey: string; cases: any[]; size?: "default" | "sm" }) {
  const router = useRouter();
  const { toast } = useToast();
  const { reload: reloadActiveRuns } = useContext(ActiveRuns);
  const [busy, setBusy] = useState(false);
  const [choices, setChoices] = useState<any[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [targets, setTargets] = useState<Target[]>([]);
  const [targetId, setTargetId] = useState("");
  const kind = targets.find((t) => t.id === targetId)?.kind || "";
  const fits = (c: any) => !kind || !c.kinds || c.kinds.includes(kind);
  const NEEDS: Record<string, string> = { browser: "Needs a browser test", manual: "Needs a person", api: "Needs an API or browser test", unit: "" };
  const pickTarget = (id: string) => {
    setTargetId(id);
    const k = targets.find((t) => t.id === id)?.kind || "";
    setPicked((p) => p.filter((x) => { const c = choices?.find((y) => y.case_id === x); return !k || !c?.kinds || c.kinds.includes(k); }));
  };
  const waiting = cases.find((c) => c.automation === "awaiting_approval");
  const manual = cases.filter((c) => c.automation === "manual").length;

  if (waiting) return <Link href={`/runs/${waiting.automation_run}`} className={buttonVariants({ variant: "outline", size })}>Review automation scripts</Link>;
  if (!cases.length || !manual) return null;
  const choose = async () => {
    setBusy(true);
    try {
      const [list, supported] = await Promise.all([
        get<any[]>(`/api/work/stories/${storyKey}/automation-suggestion`),
        get<Target[]>(`/api/work/stories/${storyKey}/automation-targets`),
      ]);
      setChoices(list);
      setPicked(list.filter((c) => c.suggested).map((c) => c.case_id).slice(0, MAX));
      setTargets(supported);
      setTargetId("");
    } catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };
  const start = async () => {
    setBusy(true);
    try {
      const r = await send(`/api/stories/${storyKey}/automate`, { user: currentUser(), case_ids: picked, target_id: targetId });
      reloadActiveRuns();
      router.push(`/runs/${r.run_id}`);
    } catch (e: any) { toast(e.message, "error"); setBusy(false); }
  };
  return (
    <>
      <Button size={size} onClick={choose} disabled={busy} className="gap-1.5">
        <Bot className="size-4" aria-hidden />{busy ? "Working…" : "Automate test cases"}
      </Button>
      <Dialog open={!!choices} onOpenChange={(o) => !o && setChoices(null)}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Which cases should be automated?</DialogTitle>
            <DialogDescription>Suggested ones are ticked. QAForge writes them in batches of {CHUNK} and shows every batch in one review (up to {MAX} cases per run). A lead reviews the scripts before anything is saved.</DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="automation-target">Test type and framework</Label>
            <NativeSelect id="automation-target" value={targetId} onChange={(event) => pickTarget(event.target.value)} disabled={!targets.length}>
              <option value="">Choose a detected framework</option>
              {targets.map((target) => <option key={target.id} value={target.id}>{target.kind === "api" ? "API" : target.kind} · {target.label} · {target.language} · {target.directory}</option>)}
            </NativeSelect>
            {!targets.length && <p className="text-sm text-muted-foreground">No supported framework detected. Add or sync the repository’s test setup to generate scripts.</p>}
          </div>
          <ul className="max-h-80 space-y-2 overflow-auto">
            {choices?.map((c) => (
              <li key={c.case_id}>
                <label className="flex items-start gap-2 text-sm">
                  <Checkbox checked={picked.includes(c.case_id)} disabled={!fits(c) || (!picked.includes(c.case_id) && picked.length >= MAX)}
                    onCheckedChange={(v) => setPicked((p) => (v ? [...p, c.case_id] : p.filter((x) => x !== c.case_id)))} />
                  <span className={fits(c) ? "" : "opacity-60"}>
                    <span className="font-semibold text-heading">{c.title}</span>
                    {c.test_type && <Badge variant={c.test_type === "manual" ? "gray" : "indigo"} className="ml-2 align-middle">{c.test_type === "api" ? "API" : c.test_type}</Badge>}
                    {!fits(c) && NEEDS[c.test_type] && <span className="block text-xs font-semibold text-amber">{NEEDS[c.test_type]}: {c.test_type_reason}</span>}
                    {c.reason && <span className="block text-xs text-muted-foreground">{c.reason}</span>}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <DialogFooter>
            <Button variant="outline" onClick={() => setChoices(null)}>Cancel</Button>
            <Button disabled={busy || !picked.length || !targetId} onClick={start}>Automate {picked.length}{picked.length > CHUNK ? ` in ${Math.ceil(picked.length / CHUNK)} batches` : ""}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
