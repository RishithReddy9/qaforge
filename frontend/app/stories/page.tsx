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
      <PageHeader title="Stories" kicker="Open a story to see its next step" />
      <ErrorNote error={error} />
      <Card><CardContent>
        {!data?.length ? <Empty>No stories yet. They appear after an admin connects Jira in Setup and the first sync finishes.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Key</TableHead><TableHead>Title</TableHead><TableHead>Jira status</TableHead><TableHead>Module</TableHead><TableHead>How unclear</TableHead><TableHead>Progress</TableHead></TableRow></TableHeader><TableBody>
            {data.map((s) => (
              <TableRow key={s.id} className="hover:bg-muted">
                <TableCell className="py-2.5 pr-3 font-mono text-xs"><Link className="text-primary font-semibold" href={`/stories/${s.external_id}`}>{s.external_id}</Link></TableCell>
                <TableCell className="pr-3 text-heading">{s.title}</TableCell>
                <TableCell className="pr-3"><Badge variant={s.status === "Ready for QA" ? "indigo" : "gray"}>{s.status}</Badge></TableCell>
                <TableCell className="pr-3 text-xs text-muted-foreground">{s.module}</TableCell>
                <TableCell className="pr-3">{s.ambiguity_score == null ? "—" :
                  <Badge variant={s.ambiguity_score > 0.5 ? "rose" : s.ambiguity_score > 0.3 ? "amber" : "teal"}>{s.ambiguity_score > 0.5 ? "very" : s.ambiguity_score > 0.3 ? "somewhat" : "clear"}</Badge>}</TableCell>
                <TableCell className="pr-3">{s.latest_run ? <Link href={`/runs/${s.latest_run.id}`}><Status s={s.latest_run.status} /></Link> : <span className="text-xs text-muted-foreground">never</span>}</TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </CardContent></Card>
    </div>
  );
}
