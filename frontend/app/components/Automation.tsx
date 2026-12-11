"use client";
// How a test case gets executed (Manual / Automated), and the button that starts automation for a story.
import { Bot, Hand, Hourglass } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { currentUser, get, send } from "../lib/api";
import { useToast } from "../lib/toast";

export function AutomationBadge({ value }: { value: string }) {
  if (value === "automated") return <Badge variant="teal" className="gap-1"><Bot className="size-3" aria-hidden />Automated</Badge>;
  const waiting: Record<string, string> = { awaiting_approval: "Script in review", awaiting_merge: "Waiting to be merged", awaiting_ci: "Waiting to pass in CI" };
  if (waiting[value]) return <Badge variant="amber" className="gap-1"><Hourglass className="size-3" aria-hidden />{waiting[value]}</Badge>;
  return <Badge variant="gray" className="gap-1"><Hand className="size-3" aria-hidden />Manual</Badge>;
}

/** `cases` are the published cases of one story. */
export function AutomateButton({ storyKey, cases, size = "default" }: { storyKey: string; cases: any[]; size?: "default" | "sm" }) {
  const router = useRouter();
  const { toast } = useToast();
  const [busy, setBusy] = useState(false);
  const [offer, setOffer] = useState<{ batch: number; cases: any[] } | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const waiting = cases.find((c) => c.automation === "awaiting_approval");
  const manual = cases.filter((c) => c.automation === "manual").length;

  if (waiting) return <Link href={`/runs/${waiting.automation_run}`} className={buttonVariants({ variant: "outline", size })}>Review automation scripts</Link>;
  if (!cases.length || !manual) return null;
  const open = async () => {
    setBusy(true);
    try {
      const r = await get(`/api/stories/${storyKey}/automation`);
      setOffer(r);
      setChosen(r.cases.filter((c: any) => c.suggested).map((c: any) => c.id));
    } catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };
  const start = async () => {
    setBusy(true);
    try {
      const r = await send(`/api/stories/${storyKey}/automate`, { user: currentUser(), case_ids: chosen });
      router.push(`/runs/${r.run_id}`);
    } catch (e: any) { toast(e.message, "error"); setBusy(false); }
  };
  const full = !!offer && chosen.length >= offer.batch;
  return (
    <>
      <Button size={size} onClick={open} disabled={busy} className="gap-1.5">
        <Bot className="size-4" aria-hidden />Automate…
      </Button>
      <Dialog open={!!offer} onOpenChange={(v) => { if (!v) setOffer(null); }}>
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Which cases should be automated?</DialogTitle>
            <DialogDescription>The ticked ones are suggested. Choose up to {offer?.batch} at a time.</DialogDescription>
          </DialogHeader>
          <ul className="space-y-2">
            {offer?.cases.map((c: any) => (
              <li key={c.id}>
                <label className="flex items-start gap-3 rounded-lg border px-3 py-2 text-sm">
                  <Checkbox className="mt-0.5" checked={chosen.includes(c.id)} disabled={full && !chosen.includes(c.id)}
                    onCheckedChange={(v) => setChosen((now) => (v === true ? [...now, c.id] : now.filter((x) => x !== c.id)))} />
                  <span className="min-w-0">
                    <span className="block font-semibold text-heading">{c.id} · {c.title}</span>
                    <span className="block text-xs text-muted-foreground">{c.reason}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOffer(null)}>Cancel</Button>
            <Button onClick={start} disabled={busy || !chosen.length}>{busy ? "Starting…" : `Automate ${chosen.length} test case${chosen.length === 1 ? "" : "s"}`}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
