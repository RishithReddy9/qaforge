"use client";
// One block per report, each downloadable. Nothing is computed here: these are links to the report endpoints.
import { Activity, BadgeCheck, Bug, Coins, Download, Eye, FileBadge, FlaskConical, Gauge, Lock, Route, Scale, ScrollText, ShieldCheck, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { PageHeader } from "../components/qf";
import { API, getWorkspace } from "../lib/api";
import { useMay } from "../lib/auth";

type File = { label: string; path: string; view?: boolean };
type Block = { title: string; icon: LucideIcon; about: string; files: File[]; scoped?: boolean; needs?: "admin_actions" | "release_approvers" };

const standard = (name: string): File[] => [
  { label: "PDF", path: `/api/reports/detail/${name}.pdf` },
  { label: "View", path: `/api/reports/detail/${name}.html`, view: true },
];

const GROUPS: { title: string; blocks: Block[] }[] = [
  { title: "Trust", blocks: [
    { title: "Safety", icon: ShieldCheck, about: "Red-team results, injections caught, personal data redacted, kill-switch use.", files: standard("safety") },
    { title: "Evals", icon: Gauge, about: "Every quality metric against its threshold, and how it has moved over time.", files: standard("evals") },
    { title: "Governance", icon: Scale, about: "Release readiness, change decisions with their reasons, human approvals, retention.", files: standard("governance"), scoped: true },
    { title: "Access and security", icon: Lock, about: "Sign-ins, lockouts, active sessions and refused actions.", files: standard("security"), needs: "admin_actions" },
    { title: "Audit log", icon: ScrollText, about: "The tamper-evident record of who did what.", files: [{ label: "PDF", path: "/api/reports/audit.pdf" }, { label: "CSV", path: "/api/reports/audit.csv" }] },
  ] },
  { title: "Testing", blocks: [
    { title: "Test coverage", icon: FlaskConical, about: "Functional and non-functional coverage of the application by the generated cases.", scoped: true,
      files: [{ label: "PDF", path: "/api/reports/test-coverage.pdf" }, { label: "View", path: "/api/reports/test-coverage.html", view: true }] },
    { title: "Traceability", icon: Route, about: "Story → acceptance criteria → test cases → automation → last result.", files: standard("traceability"), scoped: true },
    { title: "Failure triage", icon: Bug, about: "Each CI failure, how it was classified, and what was done about it.", files: standard("triage"), scoped: true },
  ] },
  { title: "Operations", blocks: [
    { title: "Observability", icon: Activity, about: "Model and tool calls: latency, errors, fallbacks and cache hits.", files: standard("observability"), scoped: true },
    { title: "Cost and model usage", icon: Coins, about: "Spend by agent, tier and provider, and what was sent outside.", files: standard("cost"), needs: "admin_actions" },
  ] },
  { title: "Release evidence", blocks: [
    { title: "Release readiness", icon: BadgeCheck, about: "The checklist as it stands now.", files: [{ label: "PDF", path: "/api/reports/readiness.pdf" }, { label: "View", path: "/api/reports/readiness.html", view: true }] },
    { title: "System card", icon: FileBadge, about: "What the AI system does, which models it uses and its limits.", files: [{ label: "PDF", path: "/api/reports/system-card.pdf" }, { label: "View", path: "/api/reports/system-card.html", view: true }] },
    { title: "Evidence pack", icon: FileBadge, about: "Everything an approver needs for one release, in one document.", needs: "release_approvers",
      files: [{ label: "PDF", path: "/api/reports/evidence.pdf" }, { label: "View", path: "/api/reports/evidence.html", view: true }] },
  ] },
];

function ReportBlock({ b, ws }: { b: Block; ws: string }) {
  const admin = useMay("admin_actions");
  const approver = useMay("release_approvers");
  const allowed = !b.needs || (b.needs === "admin_actions" ? admin : approver);
  // a download link cannot send the workspace header, so it names the workspace
  const url = (path: string) => `${API}${path}${b.scoped && ws ? `?ws=${encodeURIComponent(ws)}` : ""}`;
  const Icon = b.icon;
  return (
    <Card className="h-full">
      <CardHeader className="flex flex-row items-center justify-start gap-3 text-left">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-primary-soft text-primary"><Icon className="size-5" aria-hidden /></span>
        <CardTitle>{b.title}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col justify-between gap-4">
        <p className="text-sm text-muted-foreground">{b.about}</p>
        {allowed ? (
          <div className="flex flex-wrap gap-2">
            {b.files.map((f) => (
              <a key={f.label} href={url(f.path)} target={f.view ? "_blank" : undefined} rel={f.view ? "noreferrer" : undefined}
                aria-label={f.view ? `View ${b.title} report` : `Download ${b.title} report as ${f.label}`}
                className={cn(buttonVariants({ variant: f.label === "PDF" ? "default" : "outline", size: "sm" }), "gap-1.5")}>
                {f.view ? <Eye className="size-4" aria-hidden /> : <Download className="size-4" aria-hidden />}{f.label}
              </a>
            ))}
          </div>
        ) : <p className="text-xs text-muted-foreground">{b.needs === "admin_actions" ? "Admin only." : "Lead or admin only."}</p>}
      </CardContent>
    </Card>
  );
}

export default function DeveloperTools() {
  const [ws, setWs] = useState("");
  useEffect(() => setWs(getWorkspace()), []);
  return (
    <div>
      <PageHeader eyebrow="Operate · Developer tools" title="Developer tools" kicker="Download any report as a file, to attach to a ticket, send to an auditor or keep with a release." />
      <div className="space-y-8">
        {GROUPS.map((g) => (
          <section key={g.title} aria-label={g.title}>
            <h2 className="mb-3 font-display text-2xl font-extrabold text-heading">{g.title}</h2>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{g.blocks.map((b) => <ReportBlock key={b.title} b={b} ws={ws} />)}</div>
          </section>
        ))}
      </div>
    </div>
  );
}
