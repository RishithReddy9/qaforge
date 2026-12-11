"use client";
import { DetailReport } from "../components/DetailReport";
import { PageHeader } from "../components/qf";
import { ReportDownloads } from "../components/ReportDownloads";
import { RunReports } from "../components/admin/sections";
import { Tabs, TabDef } from "../components/Tabs";
import { useMay } from "../lib/auth";

export default function OversightReports() {
  const admin = useMay("admin_actions");
  const detail = (id: string, label: string): TabDef => ({ id, label, render: () => <DetailReport name={id} /> });
  const tabs: TabDef[] = [
    { id: "downloads", label: "Downloads", render: () => <ReportDownloads /> },
    detail("evals", "Eval trend"),
    detail("safety", "Safety"),
    ...(admin ? [detail("security", "Security"), detail("cost", "Cost & models")] : []),
    { id: "runs", label: "Per run", render: () => <RunReports /> },
  ];
  return (
    <div>
      <PageHeader eyebrow="AI oversight · Reports" title="Oversight reports" kicker="Safety, evals, governance, cost, the audit log and release evidence." />
      {/* remounted when the admin tabs appear, so a link such as /oversight#cost still opens the right one */}
      <Tabs key={tabs.length} tabs={tabs} />
    </div>
  );
}
