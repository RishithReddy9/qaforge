"use client";
import { PageHeader } from "../components/qf";
import { Tabs } from "../components/Tabs";
import { AgentControls } from "../components/admin/AgentControls";
import { Guardrails, Safety } from "../components/admin/sections";

export default function SafetyPage() {
  return (
    <div>
      <PageHeader eyebrow="AI oversight · Safety" title="Safety & guardrails" kicker="Prompt injection, personal data, secrets, content safety and red-teaming" />
      <p className="mb-4 rounded-lg border border-amber/40 bg-amber-soft px-3 py-2 text-sm text-amber">
        Injection detection catches known wordings, including some paraphrases and Hindi. It will never catch everything, so a person still approves every write.
        Names and addresses are redacted only when Azure PII detection is configured; otherwise they are not redacted.
      </p>
      <Tabs tabs={[
        { id: "controls", label: "Kill switch & budgets", render: () => <AgentControls /> },
        { id: "redteam", label: "Red-team", render: () => <Safety /> },
        { id: "guardrails", label: "Guardrail activity", render: () => <Guardrails /> },
      ]} />
    </div>
  );
}
