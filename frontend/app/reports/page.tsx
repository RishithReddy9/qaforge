"use client";
import { PageHeader } from "../components/qf";
import { Reports } from "../components/admin/sections";
import { DetailReport } from "../components/DetailReport";
import { Tabs, TabDef } from "../components/Tabs";
import { useMay } from "../lib/auth";

export default function ReportsPage() {
  const admin = useMay("admin_actions");
  const detail = (id: string, label: string): TabDef => ({ id, label, render: () => <DetailReport name={id} /> });
  const tabs: TabDef[] = [
    { id: "overview", label: "Overview", render: () => <Reports /> },
    detail("traceability", "Traceability"),
    detail("triage", "Failure triage"),
    detail("evals", "Eval trend"),
    detail("safety", "Safety"),
    ...(admin ? [detail("security", "Security"), detail("cost", "Cost & models")] : []),
  ];
  return (
    <div>
      <PageHeader eyebrow="Trust · Reports" title="Reports" kicker="Test coverage, traceability, triage, evals, safety, security and cost. Every report can be exported as a PDF." />
      {/* remounted when the admin tabs appear, so a link such as /reports#cost still opens the right one */}
      <Tabs key={tabs.length} tabs={tabs} />
    </div>
  );
}
