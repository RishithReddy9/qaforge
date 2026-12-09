"use client";
import { useState } from "react";
import { currentUser, send } from "../../lib/api";
import { useToast } from "../../lib/toast";
import { Badge, Btn, Card, Empty } from "../../components/ui";

const TONE: Record<string, string> = { resolved: "teal", confirmed: "teal", corrected: "indigo", open: "amber" };

/** Assumptions QAForge made instead of asking the PO. Confirm or correct them in one batch, any time. */
export default function Assumptions({ storyKey, items, onChanged }: { storyKey: string; items: any[]; onChanged: () => void }) {
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const { toast } = useToast();
  const open = items.filter((x) => x.status === "open");
  const resolved = items.filter((x) => x.status === "resolved");
  const decided = items.filter((x) => x.status === "confirmed" || x.status === "corrected");

  const act = async (fn: () => Promise<any>) => {
    setBusy(true);
    try { await fn(); onChanged(); } catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };
  const review = (id: string, statement?: string) =>
    act(async () => {
      const r = await send(`/api/assumptions/${id}/review`, { statement, user: currentUser() });
      if (r.affected_cases?.length) toast(`Corrected. Re-check ${r.affected_cases.length} test case(s): ${r.affected_cases.join(", ")}. Re-run “Generate test cases” to regenerate them.`, "info");
    });

  return (
    <Card title={`Assumptions ${open.length ? `· ${open.length} to confirm` : ""}`}
      actions={open.length > 1 ? <Btn small disabled={busy} onClick={() => act(() => send(`/api/stories/${storyKey}/assumptions/confirm-all`, { user: currentUser() }))}>Confirm all</Btn> : undefined}>
      {!items.length ? <Empty>No assumptions yet — they appear after the first run.</Empty> : (
        <div className="space-y-3 text-sm">
          {open.map((x) => (
            <div key={x.id} className="rounded-lg bg-amber-soft/40 px-3 py-2">
              <div className="flex items-center gap-2"><Badge tone="amber">{x.key}</Badge><span className="text-xs text-muted truncate">{x.question}</span></div>
              <div className="mt-1">{x.statement}</div>
              <div className="mt-2 flex gap-2">
                <input className="flex-1 min-w-0 border border-line rounded-lg px-2 py-1 text-xs bg-white" placeholder="Correct it…"
                  value={edit[x.id] || ""} onChange={(e) => setEdit({ ...edit, [x.id]: e.target.value })} />
                <Btn small disabled={busy} onClick={() => review(x.id, edit[x.id]?.trim() || undefined)}>{edit[x.id]?.trim() ? "Correct" : "Confirm"}</Btn>
              </div>
            </div>
          ))}
          {decided.length > 0 && (
            <ul className="space-y-1">{decided.map((x) => (
              <li key={x.id} className="text-[13px]"><Badge tone={TONE[x.status]}>{x.key} {x.status}</Badge> {x.statement}</li>
            ))}</ul>
          )}
          {resolved.length > 0 && (
            <details>
              <summary className="cursor-pointer text-xs text-muted">{resolved.length} answered from project context / documents</summary>
              <ul className="mt-2 space-y-1.5">{resolved.map((x) => (
                <li key={x.id} className="text-[13px]"><Badge tone="teal" title={x.question}>{x.source}</Badge> {x.statement}</li>
              ))}</ul>
            </details>
          )}
        </div>
      )}
    </Card>
  );
}
