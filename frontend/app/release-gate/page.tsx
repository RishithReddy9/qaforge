"use client";
import { PageHeader } from "../components/qf";
import { Tabs } from "../components/Tabs";
import { Changes } from "./Changes";
import { Releases } from "./Releases";

export default function TestEvidence() {
  return (
    <div>
      <PageHeader title="Test evidence" kicker="What has been tested for a change, and what to look at more closely. It warns; it never blocks." />
      <Tabs tabs={[
        { id: "changes", label: "Changes", render: () => <Changes /> },
        { id: "releases", label: "Releases", render: () => <Releases /> },
      ]} />
    </div>
  );
}
