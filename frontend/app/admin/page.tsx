"use client";
import { PageHeader } from "../components/qf";
import { Tabs } from "../components/Tabs";
import { Agents, Knowledge, Llm, Memory, ProjectContext, Runs } from "../components/admin/sections";

export default function Operations() {
  return (
    <div>
      <PageHeader title="Operations" kicker="Agents, models, runs and the knowledge they use" />
      <Tabs tabs={[
        { id: "agents", label: "Agents", render: () => <Agents /> },
        { id: "models", label: "Models & fallbacks", render: () => <Llm /> },
        { id: "runs", label: "Runs & traces", render: () => <Runs /> },
        { id: "context", label: "Project context", render: () => <ProjectContext /> },
        { id: "memory", label: "Team memory", render: () => <Memory /> },
        { id: "knowledge", label: "Knowledge & tools", render: () => <Knowledge /> },
      ]} />
    </div>
  );
}
