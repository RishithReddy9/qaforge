"use client";
import { PageHeader } from "../components/qf";
import { Reports } from "../components/admin/sections";

export default function ReportsPage() {
  return (
    <div>
      <PageHeader eyebrow="Trust · Reports" title="Reports" kicker="Evidence you can email or archive: readiness, system card, audit export, per-run reports" />
      <Reports />
    </div>
  );
}
