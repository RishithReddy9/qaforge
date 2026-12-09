"use client";
import Link from "next/link";
import { useState } from "react";
import { currentUser, fmtDate, send } from "../lib/api";
import { usePoll } from "../lib/usePoll";
import { useToast } from "../lib/toast";
import { Badge, Btn, Card, Empty, ErrorNote, PageHeader, SkeletonRows, Status, Table } from "../components/ui";

const CAT_TONE: Record<string, string> = { product_bug: "rose", flaky: "amber", script_locator: "indigo", environment: "gray", test_data: "gray" };

export default function Triage() {
  const { data, error, reload } = usePoll<any[]>("/api/ci/runs", 2500, () => true);
  const { data: defects } = usePoll<any[]>("/api/defects", 4000, () => true);
  const [busy, setBusy] = useState("");
  const { toast } = useToast();

  const triage = async (ci_run_id: string, test?: string) => {
    setBusy(test || ci_run_id);
    try { await send("/api/ci/triage", { ci_run_id, test, user: currentUser() }); setTimeout(reload, 1500); }
    catch (e: any) { toast(e.message, "error"); } finally { setBusy(""); }
  };

  return (
    <div>
      <PageHeader title="Triage board" kicker="Failure intelligence">
        <Btn kind="secondary" onClick={async () => { await send("/api/ci/sync"); reload(); }}>Sync CI</Btn>
      </PageHeader>
      <ErrorNote error={error} />
      {!data && !error ? <Card><SkeletonRows rows={5} /></Card> : !data?.length ? <Card><Empty action={<Btn small onClick={async () => { await send("/api/ci/sync"); reload(); }}>Sync CI now</Btn>}>No CI runs synced yet.</Empty></Card> : data.map((run) => {
        const failed = run.results.filter((r: any) => r.status === "failed");
        return (
          <Card key={run.id} tour="triage-board" className="mb-5" title={<>{run.external_id} · {run.pipeline} <Status s={run.status} /></>}
            actions={failed.length > 0 && <Btn small disabled={!!busy} onClick={() => triage(run.external_id)}>Triage all {failed.length} failures</Btn>}>
            <div className="text-xs text-muted mb-3">commit {run.commit} · {fmtDate(run.started_at)} · {run.results.length} tests, {failed.length} failed</div>
            <Table head={["Test", "Result", "Category", "Confidence", "Action taken", ""]}>
              {run.results.map((r: any) => {
                const f = r.failure;
                const q = run.quarantined?.[r.test_name];
                return (
                  <tr key={r.id} className="align-top">
                    <td className="py-2 pr-3 font-mono text-xs">{r.test_name}{q && <div><Badge tone="amber">quarantined · flakiness {q.flakiness_score}</Badge></div>}</td>
                    <td className="pr-3"><Status s={r.status} />{r.error && <div className="text-[11px] text-muted mt-1 max-w-md">{r.error.slice(0, 140)}</div>}</td>
                    <td className="pr-3">{f?.category ? <Badge tone={CAT_TONE[f.category]}>{f.category.replace("_", " ")}</Badge> : "—"}</td>
                    <td className="pr-3 text-xs">{f?.confidence != null ? `${Math.round(f.confidence * 100)}%` : ""}</td>
                    <td className="pr-3 text-xs max-w-xs">{f?.action || (f?.status === "needs_human" ? "Waiting for a human" : f?.explanation?.slice(0, 90))}</td>
                    <td className="text-right whitespace-nowrap">
                      {r.status === "failed" && !f?.category && <Btn small disabled={!!busy} onClick={() => triage(run.external_id, r.test_name)}>Triage</Btn>}
                      {f?.workflow_run_id && <Link className="text-indigo text-xs ml-2" href={`/runs/${f.workflow_run_id}`}>details →</Link>}
                    </td>
                  </tr>
                );
              })}
            </Table>
          </Card>
        );
      })}
      <Card title="Defects" tour="triage-actions">
        {!defects?.length ? <Empty>No defects.</Empty> : (
          <Table head={["Key", "Title", "Severity", "Status", "Source", ""]}>
            {defects.map((d) => (
              <tr key={d.id}>
                <td className="py-2 pr-3 font-mono text-xs">{d.external_id || "draft"}</td>
                <td className="pr-3">{d.title}{d.body?.duplicate_reason && <div className="text-[11px] text-amber">{d.body.duplicate_reason}</div>}</td>
                <td className="pr-3"><Badge tone={d.severity === "P1" ? "rose" : "gray"}>{d.severity}</Badge></td>
                <td className="pr-3"><Status s={d.status} /></td>
                <td className="pr-3"><Badge tone={d.source === "ai" ? "indigo" : "gray"}>{d.source}</Badge></td>
                <td>{d.source === "ai" && d.status === "filed" && (
                  <Btn small kind="secondary" onClick={async () => { const r = await send(`/api/defects/${d.external_id}/fixed`); toast(`Retest queued for: ${r.rerun_tests.join(", ") || "no linked tests"}`, "success"); }}>Mark fixed → retest</Btn>)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}
