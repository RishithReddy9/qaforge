"use client";

type Stage = { label: string; match: RegExp; gate?: string };
const FLOWS: Record<string, Stage[]> = {
  story_to_tests: [
    { label: "Understand", match: /^(plan|gather|analyse)/ },
    { label: "Clarify", match: /^clarify/, gate: "clarify" },
    { label: "Design tests", match: /^(conditions|design|test_data|critic|save_drafts)/ },
    { label: "Your review", match: /^(apply_review|review)/, gate: "review" },
    { label: "Publish & learn", match: /^(publish|learn)/ },
  ],
  automate_story: [
    { label: "Write scripts", match: /^automation/ },
    { label: "Your review", match: /^gate:automation/, gate: "automation" },
    { label: "Pull request", match: /^pull|^publish_pr/, gate: "publish_pr" },
  ],
  manual_bug: [
    { label: "Draft the bug", match: /^draft/ },
    { label: "Your decision", match: /^gate:bug/, gate: "bug" },
  ],
  failure_triage: [
    { label: "Collect", match: /^(collect|gather|fetch)/ },
    { label: "Find the cause", match: /^(classify|triage|analy)/ },
    { label: "Your decision", match: /^(low_confidence|confirm)/, gate: "low_confidence" },
    { label: "Defect or fix", match: /^(bug|defect|heal|file|quarantine)/, gate: "bug|heal|quarantine" },
  ],
};

/** A guess at where the run is: gates tell us exactly, other stages follow the run's current step. */
export default function RunStepper({ workflow, status, currentStep, approvals, result }: { workflow: string; status: string; currentStep: string; approvals: any[]; result?: any }) {
  const stages = FLOWS[workflow];
  if (!stages) return null;
  const gateState = (g?: string) => { const a = g ? approvals.filter((x) => g.split("|").includes(x.gate)) : []; return a.some((x) => x.status === "pending") ? "pending" : a.length ? "done" : ""; };
  let cur = stages.findIndex((s) => s.match.test(currentStep || ""));
  const pendingIdx = stages.findIndex((s) => gateState(s.gate) === "pending");
  if (pendingIdx >= 0) cur = pendingIdx;
  const finished = status === "completed" || status === "succeeded" || status === "done";
  const failed = status === "failed";
  return (
    <ol className="mb-5 flex gap-1 overflow-x-auto pb-1" aria-label="Progress">
      {stages.map((s, i) => {
        const gs = gateState(s.gate);
        // a finished run only counts the pull request as done if it really happened
        const autoFailed = workflow === "automate_story" && s.gate === "automation" && result?.automation && !result.automation.result?.ok;
        const prStatus = result?.pull_request?.status;
        const skipped = workflow === "automate_story" && finished && gs === "" && s.gate === "publish_pr" && (!prStatus || ["skipped", "not_configured", "rejected"].includes(prStatus));
        const state = autoFailed ? "failed" : skipped ? "skipped" : gs === "pending" ? "waiting" : finished || gs === "done" || (cur >= 0 && i < cur) ? "done" : i === cur ? (failed ? "failed" : "active") : "todo";
        const dot = { done: "bg-teal text-card", active: "bg-primary text-card qf-pulse", waiting: "bg-amber text-card qf-pulse", failed: "bg-rose text-card", skipped: "bg-border text-muted-foreground", todo: "bg-border text-muted-foreground" }[state];
        return (
          <li key={s.label} className="flex-1 min-w-[84px]" aria-current={state === "active" || state === "waiting" ? "step" : undefined}>
            <div className="flex items-center">
              <span className={`h-6 w-6 shrink-0 rounded-full grid place-items-center text-[11px] font-semibold ${dot}`}>{state === "done" ? "✓" : state === "waiting" ? "!" : state === "failed" ? "×" : state === "skipped" ? "–" : i + 1}</span>
              {i < stages.length - 1 && <span className={`h-0.5 flex-1 mx-1 ${state === "done" ? "bg-teal" : "bg-border"}`} />}
            </div>
            <div className={`mt-1 text-[11px] leading-tight ${state === "todo" ? "text-muted-foreground" : "text-heading font-medium"}`}>{s.label}{state === "skipped" && <span className="block text-muted-foreground font-normal">not done</span>}{state === "failed" && <span className="block text-rose font-normal">failed</span>}{state === "waiting" && <span className="block text-amber font-normal">needs you</span>}</div>
          </li>
        );
      })}
    </ol>
  );
}
