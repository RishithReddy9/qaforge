"use client";
import Link from "next/link";
import { usePoll } from "../lib/usePoll";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Empty, ErrorNote, PageHeader, Status } from "../components/qf";

export default function Stories() {
  const { data, error } = usePoll<any[]>("/api/stories", 4000, () => true);
  return (
    <div>
      <PageHeader title="Stories" kicker="Your Jira stories and where each one stands" />
      <ErrorNote error={error} />
      <Card><CardContent>
        {!data?.length ? <Empty>No stories yet. They arrive from Jira within a few minutes of connecting it.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Key</TableHead><TableHead>Title</TableHead><TableHead>Jira status</TableHead><TableHead>Assigned to</TableHead><TableHead>Due</TableHead><TableHead>Test cases</TableHead></TableRow></TableHeader><TableBody>
            {data.map((s) => (
              <TableRow key={s.id} className="hover:bg-muted">
                <TableCell className="py-2.5 pr-3 font-mono text-xs"><Link className="text-primary font-semibold" href={`/stories/${s.external_id}`}>{s.external_id}</Link></TableCell>
                <TableCell className="pr-3 text-heading">{s.title}</TableCell>
                <TableCell className="pr-3"><Badge variant={s.status === "Ready for QA" ? "indigo" : "gray"}>{s.status}</Badge></TableCell>
                <TableCell data-label="Assigned to" className="pr-3 text-xs">{s.assignment.assignee || <span className="text-muted-foreground">nobody</span>}</TableCell>
                <TableCell data-label="Due" className="pr-3 text-xs">{s.assignment.due || "—"}</TableCell>
                <TableCell data-label="Test cases" className="pr-3">{s.latest_run ? <Link href={`/runs/${s.latest_run.id}`}><Status s={s.latest_run.status} /></Link> : <span className="text-xs text-muted-foreground">not started</span>}</TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}
