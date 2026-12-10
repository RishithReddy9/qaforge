"use client";
import Link from "next/link";
import { AuditTrail } from "../components/governance/AuditTrail";
import { Changes } from "../components/governance/Changes";
import { Controls } from "../components/governance/Controls";
import { Overview } from "../components/governance/Overview";
import { ReleaseSignoff } from "../components/admin/ReleaseSignoff";
import { SignIns } from "../components/admin/SignIns";
import { ErrorNote, PageHeader, SkeletonRows } from "../components/qf";
import { Tabs } from "../components/Tabs";
import { useLoad } from "../lib/useLoad";

export default function GovernancePage() {
  const { data, error, load } = useLoad<any>("/api/governance/dashboard");
  return (
    <div>
      <PageHeader eyebrow="Trust · Governance & security" title="Governance & security" kicker="Whether it is fit to release, who may approve what, and a record of everything that happened.">
        <Link href="/users" className="text-sm font-semibold text-primary hover:underline">Manage users and MFA →</Link>
      </PageHeader>
      <ErrorNote error={error} />
      {!data ? !error && <SkeletonRows rows={8} /> : (
        <Tabs tabs={[
          { id: "overview", label: "Overview", render: () => <Overview data={data} /> },
          { id: "changes", label: `Changes${data.stats.pending_changes ? ` (${data.stats.pending_changes})` : ""}`, render: () => <Changes onChanged={load} /> },
          { id: "signoff", label: "Release sign-off", render: () => <ReleaseSignoff ready={data.readiness.ready} onSigned={load} /> },
          { id: "controls", label: "Controls", render: () => <Controls c={data.controls} /> },
          { id: "access", label: "Access", render: () => <SignIns /> },
          { id: "audit", label: "Audit trail", render: () => <AuditTrail /> },
        ]} />
      )}
    </div>
  );
}
