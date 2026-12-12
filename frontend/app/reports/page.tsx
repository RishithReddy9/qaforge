"use client";
import { PageHeader, Empty } from "../components/qf";
import { DetailReport } from "../components/DetailReport";
import { ReportDownloads } from "../components/ReportDownloads";
import { TestCoverageReport } from "../components/TestCoverageReport";
import { PackLinks } from "../components/admin/ReleaseSignoff";
import { Tabs } from "../components/Tabs";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { fmtDate } from "../lib/api";
import { useLoad } from "../lib/useLoad";

function SignOffs() {
  const { data } = useLoad<any[]>("/api/governance/signoffs");
  return (
    <Card><CardHeader><CardTitle>Release sign-offs</CardTitle></CardHeader><CardContent>
      {!data?.length ? <Empty>No release has been signed off yet.</Empty> : (
        <ul className="divide-y divide-border text-sm">
          {data.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span><b>{s.release}</b> <Badge variant={s.decision === "approved" ? "teal" : "rose"}>{s.decision}</Badge> <span className="text-xs text-muted-foreground">{s.signed_by} · {fmtDate(s.ts)}</span></span>
              <PackLinks query={`signoff=${s.id}`} label={`Evidence for ${s.release}`} />
            </li>
          ))}
        </ul>
      )}
    </CardContent></Card>
  );
}

export default function ReportsPage() {
  return (
    <div>
      <PageHeader eyebrow="Work · Reports" title="Reports" kicker="Coverage, traceability, failures and sign-off. Every report can be saved as a file." />
      <Tabs tabs={[
        { id: "coverage", label: "Coverage", render: () => <TestCoverageReport /> },
        { id: "traceability", label: "Traceability", render: () => <DetailReport name="traceability" /> },
        { id: "triage", label: "Failures", render: () => <DetailReport name="triage" /> },
        { id: "signoff", label: "Sign-off", render: () => <SignOffs /> },
        { id: "downloads", label: "Downloads", render: () => <ReportDownloads area="testing" /> },
      ]} />
    </div>
  );
}
