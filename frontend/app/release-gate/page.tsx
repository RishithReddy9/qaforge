"use client";
import { PageHeader } from "../components/qf";
import { Changes } from "./Changes";

export default function TestEvidence() {
  return (
    <div>
      <PageHeader title="Test evidence" kicker="What has been tested for a change, and what to look at more closely. It warns; it never blocks." />
      <Changes />
    </div>
  );
}
