"use client";
import { PageHeader } from "../components/qf";
import { Evals } from "../components/admin/sections";
import { Tabs } from "../components/Tabs";
import { OnlineEvals } from "./OnlineEvals";
import { OfflineDeepEval } from "./OfflineDeepEval";

export default function EvalsPage() {
  return (
    <div>
      <PageHeader eyebrow="Trust · Evals" title="Evaluations" kicker="Synthetic eval runs and quality signals from real workspace activity." />
      <Tabs tabs={[
        { id: "offline", label: "Offline evals", render: () => <div className="space-y-5"><OfflineDeepEval /><Evals /></div> },
        { id: "online", label: "Online evals", render: () => <OnlineEvals /> },
      ]} />
    </div>
  );
}
