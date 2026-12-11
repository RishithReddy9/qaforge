"use client";
// The reports testers use. Safety, evals, governance, cost and the audit log are in AI oversight.
import { CoverageCard } from "../components/CoverageCard";
import { DetailReport } from "../components/DetailReport";
import { PageHeader } from "../components/qf";
import { Tabs } from "../components/Tabs";
import { TestCoverageReport } from "../components/TestCoverageReport";

export default function ReportsPage() {
  return (
    <div>
      <PageHeader title="Reports" kicker="What is covered, what each story was tested with, and what failed. Every report can be saved as a PDF." />
      <Tabs tabs={[
        { id: "coverage", label: "Coverage", render: () => <div className="space-y-5"><TestCoverageReport /><CoverageCard /></div> },
        { id: "traceability", label: "Traceability", render: () => <DetailReport name="traceability" /> },
        { id: "triage", label: "Failures", render: () => <DetailReport name="triage" /> },
        { id: "signoff", label: "Sign-off", render: () => <DetailReport name="signoff" /> },
      ]} />
    </div>
  );
}
