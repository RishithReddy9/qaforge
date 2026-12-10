"use client";
import { PageHeader } from "../components/qf";
import { Tabs } from "../components/Tabs";
import { AgentControls } from "../components/admin/AgentControls";
import { Guardrails, Safety } from "../components/admin/sections";

export default function SafetyPage() {
  return (
    <div>
      <PageHeader eyebrow="Trust · Safety" title="Safety & guardrails" kicker="Prompt injection, personal data, secrets, content safety and red-teaming" />
      <Tabs tabs={[
        { id: "controls", label: "Kill switch & budgets", render: () => <AgentControls /> },
        { id: "redteam", label: "Red-team", render: () => <Safety /> },
        { id: "guardrails", label: "Guardrail activity", render: () => <Guardrails /> },
      ]} />
    </div>
  );
}
