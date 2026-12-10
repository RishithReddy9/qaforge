"use client";
import Link from "next/link";
import { PageHeader } from "../components/qf";
import { Tabs } from "../components/Tabs";
import { Audit, SecurityPosture } from "../components/admin/sections";
import { SignIns } from "../components/admin/SignIns";

export default function SecurityPage() {
  return (
    <div>
      <PageHeader eyebrow="Trust · Security" title="Security" kicker="Sign-in, roles, data handling and the tamper-evident audit trail">
        <Link href="/users" className="text-sm text-primary underline">Manage users and MFA →</Link>
      </PageHeader>
      <Tabs tabs={[
        { id: "posture", label: "Posture", render: () => <SecurityPosture /> },
        { id: "signins", label: "Sign-ins & sessions", render: () => <SignIns /> },
        { id: "audit", label: "Audit log", render: () => <Audit /> },
      ]} />
    </div>
  );
}
