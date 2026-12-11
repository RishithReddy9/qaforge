"use client";
// How a test case gets executed (Manual / Automated), and the button that starts automation for a story.
import { Bot, Hand, Hourglass } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { currentUser, send } from "../lib/api";
import { useToast } from "../lib/toast";

const BATCH = 8; // the server automates at most this many per run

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
  const waiting = cases.find((c) => c.automation === "awaiting_approval");
  const manual = cases.filter((c) => c.automation === "manual").length;

  if (waiting) return <Link href={`/runs/${waiting.automation_run}`} className={buttonVariants({ variant: "outline", size })}>Review automation scripts</Link>;
  if (!cases.length || !manual) return null;
  const start = async () => {
    setBusy(true);
    try {
      const r = await send(`/api/stories/${storyKey}/automate`, { user: currentUser() });
      router.push(`/runs/${r.run_id}`);
    } catch (e: any) { toast(e.message, "error"); setBusy(false); }
  };
  const n = Math.min(manual, BATCH);
  return (
    <Button size={size} onClick={start} disabled={busy} className="gap-1.5">
      <Bot className="size-4" aria-hidden />{busy ? "Starting…" : `Automate ${n} test case${n > 1 ? "s" : ""}`}
    </Button>
  );
}
