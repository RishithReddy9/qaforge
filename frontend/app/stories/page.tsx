"use client";
import Link from "next/link";
import { usePoll } from "../lib/usePoll";
import { Badge, Card, Empty, ErrorNote, PageHeader, Status, Table } from "../components/ui";

export default function Stories() {
  const { data, error } = usePoll<any[]>("/api/stories", 4000, () => true);
  return (
    <div>
      <PageHeader title="Stories" kicker="Requirement intelligence" />
      <ErrorNote error={error} />
      <Card>
        {!data?.length ? <Empty>No stories yet — run ingestion (python scripts/dev.py ingest).</Empty> : (
          <Table head={["Key", "Title", "Jira status", "Module", "Ambiguity", "Latest QAForge run"]}>
            {data.map((s) => (
              <tr key={s.id} className="hover:bg-canvas">
                <td className="py-2.5 pr-3 font-mono text-xs"><Link className="text-indigo font-semibold" href={`/stories/${s.external_id}`}>{s.external_id}</Link></td>
                <td className="pr-3 text-navy">{s.title}</td>
                <td className="pr-3"><Badge tone={s.status === "Ready for QA" ? "indigo" : "gray"}>{s.status}</Badge></td>
                <td className="pr-3 text-xs text-muted">{s.module}</td>
                <td className="pr-3">{s.ambiguity_score == null ? "—" :
                  <Badge tone={s.ambiguity_score > 0.5 ? "rose" : s.ambiguity_score > 0.3 ? "amber" : "teal"}>{s.ambiguity_score.toFixed(2)}</Badge>}</td>
                <td className="pr-3">{s.latest_run ? <Link href={`/runs/${s.latest_run.id}`}><Status s={s.latest_run.status} /></Link> : <span className="text-xs text-muted">never</span>}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}
