"use client";
// Setup in steps, with a health checklist that says what is still missing. Admins do everything; leads can describe applications.
import { Check, Circle, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { Empty, PageHeader, SkeletonRows } from "../components/qf";
import { get } from "../lib/api";
import { useAuth, useMay } from "../lib/auth";
import { ConnectStep } from "./ConnectStep";
import { DescribeStep } from "./DescribeStep";
import { MembersStep } from "./MembersStep";
import { WorkspaceStep } from "./WorkspaceStep";
import { WorkspaceSettings } from "./WorkspaceSettings";

const STEPS = ["Connect and test", "Create a workspace", "Assign members", "Describe the app"];

export default function Setup() {
  const { me } = useAuth();
  const admin = useMay("admin_actions");
  const lead = useMay("onboarding_approvers");
  const [step, setStep] = useState(1);
  const [health, setHealth] = useState<any>(null);
  const [workspaces, setWorkspaces] = useState<{ key: string; name: string }[]>([]);
  const [created, setCreated] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(() => {
    if (admin) get("/api/setup/health").then(setHealth).catch((e) => setError(e.message));
    get("/api/workspaces").then((r) => setWorkspaces(r.workspaces)).catch((e) => setError(e.message));
  }, [admin]);
  useEffect(() => { if (admin || lead) refresh(); }, [admin, lead, refresh]);
  useEffect(() => {
    const selectStep = () => {
      if (window.location.hash === "#workspace") setStep(2);
      if (window.location.hash === "#describe") setStep(4);
    };
    selectStep();
    window.addEventListener("hashchange", selectStep);
    return () => window.removeEventListener("hashchange", selectStep);
  }, []);

  if (me && !admin && !lead) return <><PageHeader title="Setup" /><Empty>Only an admin or a lead can use Setup.</Empty></>;

  if (me && !admin) {
    return (
      <div className="space-y-5">
        <PageHeader eyebrow="Operate · Setup" title="Setup" kicker="Describe the applications of your workspaces. An admin manages connections and members." />
        {error && <p className="text-sm text-rose">{error}</p>}
        <DescribeStep workspaces={workspaces} selected="" onSaved={refresh} />
      </div>
    );
  }

  const open = health?.items.filter((i: any) => !i.ok) || [];
  return (
    <div className="space-y-5">
      <PageHeader eyebrow="Operate · Setup" title="Setup" kicker="Connect your systems once, group each team's projects into a workspace, then choose who can see it" />
      {error && <p className="text-sm text-rose">{error}</p>}

      <Card>
        <CardHeader>
          <CardTitle>{!health ? "Setup health" : health.ready ? "Setup health · everything required is in place" : `Setup health · ${health.missing} thing${health.missing === 1 ? "" : "s"} missing`}</CardTitle>
          <CardAction><Button size="sm" variant="ghost" onClick={refresh}>Check again</Button></CardAction>
        </CardHeader>
        <CardContent>
          {!health ? <SkeletonRows /> : !open.length ? <p className="text-sm text-teal">All checks pass.</p> : (
            <ul className="grid gap-x-8 gap-y-2 md:grid-cols-2">
              {open.map((i: any) => (
                <li key={i.id} className="flex items-start gap-2.5 text-sm">
                  {i.required ? <TriangleAlert aria-label="missing" className="mt-0.5 size-4 shrink-0 text-amber" /> : <Circle aria-label="optional" className="mt-0.5 size-4 shrink-0 text-muted-foreground" />}
                  <div className="min-w-0">
                    <button type="button" className="text-left font-semibold text-heading hover:underline" onClick={() => setStep(i.step)}>{i.title}{!i.required && <span className="font-normal text-muted-foreground"> (optional)</span>}</button>
                    <div className="text-xs text-muted-foreground">{i.detail}</div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <ol className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {STEPS.map((label, i) => {
          const n = i + 1;
          const mine = health?.items.filter((x: any) => x.step === n) || [];
          // the last step is optional, so it only counts as done when every application is described
          const done = health && (n === 4 ? mine.length > 0 && mine.every((x: any) => x.ok) : !mine.some((x: any) => x.required && !x.ok));
          return (
            <li key={label}>
              <button type="button" aria-current={step === n ? "step" : undefined} onClick={() => setStep(n)}
                className={cn("flex w-full items-center gap-3 rounded-xl border bg-card px-4 py-3 text-left transition-colors hover:border-ember/60", step === n && "border-ember ring-1 ring-ember")}>
                <span className={cn("grid size-7 shrink-0 place-items-center rounded-full font-display text-sm font-extrabold", done ? "bg-teal text-card" : "border")}>{done ? <Check className="size-4" aria-label="done" /> : n}</span>
                <span className="text-sm font-semibold text-heading">{label}{n === 4 && <span className="font-normal text-muted-foreground"> (optional)</span>}</span>
              </button>
            </li>
          );
        })}
      </ol>

      {step === 1 && <ConnectStep onSaved={refresh} />}
      {step === 2 && <WorkspaceStep workspaces={workspaces} onSaved={(k) => { setCreated(k); refresh(); window.dispatchEvent(new Event("qaforge:workspaces-changed")); setStep(3); }} />}
      {step === 3 && <MembersStep workspaces={workspaces} selected={created} onSaved={refresh} />}
      {step === 4 && <DescribeStep workspaces={workspaces} selected={created} onSaved={refresh} />}

      {step === 2 && <WorkspaceSettings />}

      <div className="flex justify-between">
        <Button variant="outline" disabled={step === 1} onClick={() => setStep(step - 1)}>Back</Button>
        <Button variant="outline" disabled={step === STEPS.length} onClick={() => setStep(step + 1)}>Next step</Button>
      </div>
    </div>
  );
}
