"use client";
import { PageHeader } from "../components/qf";
import { Evals } from "../components/admin/sections";

export default function EvalsPage() {
  return (
    <div>
      <PageHeader eyebrow="AI oversight · Evals" title="Evaluations" kicker="How good the AI is, measured on real models against golden datasets" />
      <p className="mb-4 rounded-lg bg-amber-soft px-3 py-2 text-sm text-amber">The pass marks are provisional: they have not yet been set from repeated runs on real models.</p>
      <Evals />
    </div>
  );
}
