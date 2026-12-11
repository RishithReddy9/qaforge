"use client";
import { ShieldAlert } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { useLoad } from "../lib/useLoad";
import { PageHeader } from "../components/qf";
import { Tabs } from "../components/Tabs";
import { AgentControls } from "../components/admin/AgentControls";
import { Guardrails, Safety } from "../components/admin/sections";

// What these protections do not do, said where an admin looks.
function Limits() {
  const { data: cfg } = useLoad<any>("/api/config");
  return (
    <Alert className="mb-5">
      <ShieldAlert aria-hidden />
      <AlertTitle>What these checks cannot do</AlertTitle>
      <AlertDescription>
        <p>Prompt injection is detected by known patterns, so a new wording can get through. Ticket and document text is also treated as data, and every write to Jira or GitHub needs a person.</p>
        {cfg && <p>{cfg.names_redacted ? "Names and addresses are removed by Azure AI Language." : "Names and addresses are NOT removed before text reaches a model. Connect Azure AI Language (GUARDRAIL_PROVIDER=both) to remove them."}</p>}
      </AlertDescription>
    </Alert>
  );
}

export default function SafetyPage() {
  return (
    <div>
      <PageHeader eyebrow="AI oversight · Safety" title="Safety & guardrails" kicker="Prompt injection, personal data, secrets, content safety and red-teaming" />
      <Limits />
      <Tabs tabs={[
        { id: "controls", label: "Kill switch & budgets", render: () => <AgentControls /> },
        { id: "redteam", label: "Red-team", render: () => <Safety /> },
        { id: "guardrails", label: "Guardrail activity", render: () => <Guardrails /> },
      ]} />
    </div>
  );
}
