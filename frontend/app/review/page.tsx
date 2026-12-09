"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { fmtDate } from "../lib/api";
import { usePoll } from "../lib/usePoll";
import { Badge, Card, Empty, ErrorNote, PageHeader, SkeletonRows, Status, Table } from "../components/ui";

const GATE_HELP: Record<string, string> = {
  clarify: "Answer the PO questions",
  review: "Approve / edit / reject test cases",
  automation: "Review generated scripts",
  bug: "Approve bug before filing in Jira",
  heal: "Approve self-healing fix",
  publish_pr: "Approve pushing the branch and opening the pull request",
  low_confidence: "Confirm triage category",
};

export default function ReviewQueue() {
  const [status, setStatus] = useState("pending");
  const { data: raw, error } = usePoll<any[]>(`/api/approvals?status=${status === "for me" ? "pending" : status}`, 3000, () => true);
  const data = status === "for me" ? raw?.filter((a) => a.can_decide) : raw;
  const router = useRouter();
  const [cur, setCur] = useState(0);
  // J/K move, Enter or A/R open the item (approving happens on the run page, where the evidence is)
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (/INPUT|TEXTAREA|SELECT/.test(t.tagName) || e.ctrlKey || e.metaKey || !data?.length) return;
      if (e.key === "j") setCur((c) => Math.min(data.length - 1, c + 1));
      else if (e.key === "k") setCur((c) => Math.max(0, c - 1));
      else if (["Enter", "a", "r"].includes(e.key)) router.push(`/runs/${data[Math.min(cur, data.length - 1)].run_id}${e.key === "r" ? "#reject" : ""}`);
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [data, cur, router]);
  return (
    <div>
      <PageHeader title="Review queue" kicker="Human-in-the-loop">
        {["pending", "for me", "all"].map((s) => (
          <button key={s} onClick={() => setStatus(s)} className={`px-3 py-1.5 rounded-lg text-sm ${status === s ? "bg-navy text-white" : "bg-white border border-line"}`}>{s}</button>
        ))}
      </PageHeader>
      <ErrorNote error={error} />
      <Card tour="review-list">
        {!data && !error ? <SkeletonRows rows={4} /> : !data?.length ? <Empty>Nothing waiting. Agents pause here before anything is published, filed or changed.</Empty> : (
          <Table head={["Gate", "What", "Workflow", "Subject", "Status", "Created", ""]}>
            {data.map((a) => (
              <tr key={a.id} className={data.indexOf(a) === cur ? "bg-indigo-soft/60" : ""} onMouseEnter={() => setCur(data.indexOf(a))}>
                <td className="py-2.5 pr-3"><Badge tone="amber">{a.gate}</Badge></td>
                <td className="pr-3"><div className="text-navy">{a.title}</div><div className="text-xs text-muted">{GATE_HELP[a.gate]}</div>{a.request && a.status === "pending" && <div className="mt-1"><Badge tone="indigo">{a.request.by} asked a lead{a.request.note ? `: ${a.request.note}` : ""}</Badge></div>}{a.status === "pending" && a.can_decide === false && !a.request && <div className="mt-1 text-xs text-amber">Needs a lead or admin</div>}</td>
                <td className="pr-3 text-xs">{a.workflow}</td>
                <td className="pr-3 text-xs">{a.subject}</td>
                <td className="pr-3"><Status s={a.status} /></td>
                <td className="pr-3 text-xs text-muted">{fmtDate(a.created_at)}</td>
                <td><Link className="text-indigo text-sm font-medium" href={`/runs/${a.run_id}`}>{a.status === "pending" ? (a.can_decide === false ? "Open →" : "Review →") : "Open →"}</Link></td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      <p className="text-xs text-muted mt-3 hidden sm:block">Keyboard: <kbd className="border border-line rounded px-1">J</kbd> / <kbd className="border border-line rounded px-1">K</kbd> move, <kbd className="border border-line rounded px-1">Enter</kbd> or <kbd className="border border-line rounded px-1">A</kbd> open to approve, <kbd className="border border-line rounded px-1">R</kbd> open to reject. You always see the evidence first.</p>
    </div>
  );
}
