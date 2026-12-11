"use client";
// One path for a story, with the one thing to do next: Questions → Cases → Review → Automate → Results.
import { Check } from "lucide-react";
import Link from "next/link";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { AutomateButton } from "../../components/Automation";
import { usePoll } from "../../lib/usePoll";

const STEPS = ["Questions", "Cases", "Review", "Automate", "Results"];

export function StoryPath({ storyKey, runs, cases, starting, onStart }: { storyKey: string; runs: any[]; cases: any[]; starting: boolean; onStart: () => void }) {
  const { data: approvals } = usePoll<any[]>("/api/approvals", 5000, () => true);
  const mine = (approvals || []).filter((a) => a.subject === storyKey);
  const active = runs.find((r) => r.workflow === "story_to_tests" && ["running", "waiting_approval"].includes(r.status));
  const latest = runs.find((r) => r.workflow === "story_to_tests");
  const question = mine.find((a) => a.gate === "clarify");
  const review = mine.find((a) => a.gate === "review");
  const code = mine.find((a) => ["automation", "publish_pr"].includes(a.gate));
  const recorded = cases.filter((c) => c.result !== "not_run").length;
  const automated = cases.filter((c) => c.automation === "automated").length;
  const open = (a: any) => <Link href={`/runs/${a.run_id}`} className={buttonVariants()}>Open</Link>;
  const results = <Link href={`/tests?story=${storyKey}`} className={buttonVariants({ variant: "outline" })}>Record results</Link>;

  let step = 0, title = "Create the test cases", text = "QAForge reads the story, asks what is unclear, then drafts test cases for you to review.";
  let action = <Button onClick={onStart} disabled={starting}>{starting ? "Starting…" : "Create test cases"}</Button>;
  if (question) {
    [step, title, text, action] = [0, "Answer the questions", "Something in the story is unclear.", open(question)];
  } else if (review) {
    [step, title, text, action] = [2, "Review the test cases", "Nothing enters the library until you approve it.", open(review)];
  } else if (active) {
    [step, title, text, action] = [1, "Writing test cases…", "This usually takes a minute or two.", <Link key="a" href={`/runs/${active.id}`} className={buttonVariants({ variant: "outline" })}>Watch</Link>];
  } else if (!cases.length && latest?.status === "failed") {
    [title, text] = ["Try again", "Creating the test cases did not finish last time."];
  } else if (cases.length && code) {
    [step, title, text, action] = [3, "New test code is waiting for approval", "A lead reviews it before it reaches the repository.", open(code)];
  } else if (cases.length && !automated && !recorded) {
    step = 3;
    title = "Automate, or run them by hand";
    text = `${cases.length} test cases are in the library.`;
    action = <><AutomateButton storyKey={storyKey} cases={cases} />{results}</>;
  } else if (cases.length) {
    const left = cases.length - recorded;
    step = left ? 4 : 5;
    title = left ? `${left} test case${left > 1 ? "s" : ""} still to run` : "Tested";
    text = `${cases.filter((c) => c.result === "passed").length} passed, ${cases.filter((c) => c.result === "failed").length} failed, ${cases.filter((c) => c.result === "blocked").length} blocked. ${automated} automated.`;
    action = <>{results}<AutomateButton storyKey={storyKey} cases={cases} /></>;
  }

  return (
    <Card className="mb-5">
      <CardContent className="space-y-4">
        <ol className="flex gap-1" aria-label="Progress">
          {STEPS.map((s, i) => {
            // a step that was passed over is not ticked: automating is optional
            const done = i < step && !(s === "Automate" && !automated);
            return (
              <li key={s} className="min-w-0 flex-1" aria-current={i === step ? "step" : undefined}>
                <div className={cn("h-1.5 rounded-full", done ? "bg-teal" : i === step ? "bg-ember" : "bg-border")} />
                <div className={cn("mt-1 flex items-center gap-1 truncate text-[11px]", i === step ? "font-bold text-heading" : "text-muted-foreground")}>
                  {done && <Check className="size-3 shrink-0 text-teal" aria-hidden />}{s}
                </div>
              </li>
            );
          })}
        </ol>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="font-display text-2xl font-extrabold text-heading">{title}</div>
            <p className="text-sm text-muted-foreground">{text}</p>
          </div>
          <div className="flex flex-wrap gap-2">{action}</div>
        </div>
      </CardContent>
    </Card>
  );
}
