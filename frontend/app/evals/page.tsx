"use client";
import { PageHeader } from "../components/qf";
import { Evals } from "../components/admin/sections";

export default function EvalsPage() {
  return (
    <div>
      <PageHeader eyebrow="AI oversight · Evals" title="Evaluations" kicker="How good the AI is, measured on real models against golden datasets" />
      <Evals />
    </div>
  );
}
