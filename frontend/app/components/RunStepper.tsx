"use client";

type Stage = { label: string; match: RegExp; gate?: string };
const FLOWS: Record<string, Stage[]> = {
  story_to_tests: [
    { label: "Understand", match: /^(plan|gather|analyse)/ },
    { label: "Clarify", match: /^clarify/, gate: "clarify" },
    { label: "Design tests", match: /^(conditions|design|test_data|critic|save_drafts)/ },
    { label: "Your review", match: /^(apply_review|review)/, gate: "review" },
    { label: "Publish & learn", match: /^(publish|learn)/ },
    { label: "Automate", match: /^automation/, gate: "automation" },
    { label: "Pull request", match: /^pull|^publish_pr/, gate: "publish_pr" },
  ],
  failure_triage: [
    { label: "Collect", match: /^(collect|gather|fetch)/ },
    { label: "Classify", match: /^(classify|triage|analy)/ },
    { label: "Your decision", match: /^(low_confidence|confirm)/, gate: "low_confidence" },
    { label: "Defect or fix", match: /^(bug|defect|heal|file)/, gate: "bug" },
  ],
};

/** A guess at where the run is: gates tell us exactly, other stages follow the run's current step. */
export default function RunStepper({ workflow, status, currentStep, approvals }: { workflow: string; status: string; currentStep: string; approvals: any[] }) {
  const stages = FLOWS[workflow];
  if (!stages) return null;
  const gateState = (g?: string) => { const a = g ? approvals.filter((x) => x.gate === g) : []; return a.some((x) => x.status === "pending") ? "pending" : a.length ? "done" : ""; };
  let cur = stages.findIndex((s) => s.match.test(currentStep || ""));
  const pendingIdx = stages.findIndex((s) => gateState(s.gate) === "pending");
  if (pendingIdx >= 0) cur = pendingIdx;
  const finished = status === "completed" || status === "succeeded" || status === "done";
  const failed = status === "failed";
  return (
    <ol className="mb-5 flex gap-1 overflow-x-auto pb-1" aria-label="Progress">
      {stages.map((s, i) => {
        const gs = gateState(s.gate);
        const state = gs === "pending" ? "waiting" : finished || gs === "done" || (cur >= 0 && i < cur) ? "done" : i === cur ? (failed ? "failed" : "active") : "todo";
        const dot = { done: "bg-teal text-white", active: "bg-indigo text-white qf-pulse", waiting: "bg-amber text-white qf-pulse", failed: "bg-rose text-white", todo: "bg-line text-muted" }[state];
        return (
          <li key={s.label} className="flex-1 min-w-[84px]" aria-current={state === "active" || state === "waiting" ? "step" : undefined}>
            <div className="flex items-center">
              <span className={`h-6 w-6 shrink-0 rounded-full grid place-items-center text-[11px] font-semibold ${dot}`}>{state === "done" ? "✓" : state === "waiting" ? "!" : i + 1}</span>
              {i < stages.length - 1 && <span className={`h-0.5 flex-1 mx-1 ${state === "done" ? "bg-teal" : "bg-line"}`} />}
            </div>
            <div className={`mt-1 text-[11px] leading-tight ${state === "todo" ? "text-muted" : "text-navy font-medium"}`}>{s.label}{state === "waiting" && <span className="block text-amber font-normal">needs you</span>}</div>
          </li>
        );
      })}
    </ol>
  );
}
