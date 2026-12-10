"use client";
import { PageHeader } from "../components/qf";
import { Governance } from "../components/admin/sections";

export default function GovernancePage() {
  return (
    <div>
      <PageHeader eyebrow="Trust · Governance" title="Governance" kicker="Release readiness, approved changes to prompts, models and policy, and audit integrity" />
      <Governance />
    </div>
  );
}
