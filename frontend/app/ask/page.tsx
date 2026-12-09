"use client";
import { useState } from "react";
import { send } from "../lib/api";
import { Badge, Btn, Card, PageHeader } from "../components/ui";

type Msg = { role: "user" | "assistant"; text: string; citations?: string[]; sources?: any[]; confidence?: number; degraded?: boolean };
const SUGGESTIONS = ["How do we test refunds?", "What broke in refunds before?", "Which roles can issue a refund?", "What does the refund API return for a cancelled order?"];

export default function Ask() {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);

  const ask = async (question: string) => {
    if (!question.trim()) return;
    setMsgs((m) => [...m, { role: "user", text: question }]);
    setQ("");
    setBusy(true);
    try {
      const r = await send("/api/ask", { question });
      setMsgs((m) => [...m, { role: "assistant", text: r.answer, citations: r.citations, sources: r.sources, confidence: r.confidence, degraded: r.degraded }]);
    } catch (e: any) {
      setMsgs((m) => [...m, { role: "assistant", text: `Error: ${e.message}` }]);
    } finally { setBusy(false); }
  };

  return (
    <div className="max-w-3xl">
      <PageHeader title="Ask-QA" kicker="Team knowledge assistant" />
      <Card>
        <div className="space-y-4 min-h-[300px]">
          {msgs.length === 0 && (
            <div className="text-sm text-muted">
              Answers come only from your team&apos;s stories, bugs, test cases, docs, API spec and code, with citations.
              <div className="flex flex-wrap gap-2 mt-3">{SUGGESTIONS.map((s) => <button key={s} onClick={() => ask(s)} className="px-3 py-1.5 rounded-full border border-line text-xs hover:border-indigo">{s}</button>)}</div>
            </div>
          )}
          {msgs.map((m, i) => (
            <div key={i} className={m.role === "user" ? "text-right" : ""}>
              <div className={`inline-block text-left rounded-2xl px-4 py-2.5 text-sm max-w-[90%] ${m.role === "user" ? "bg-indigo text-white" : "bg-canvas border border-line"}`}>
                <pre className="font-sans whitespace-pre-wrap">{m.text}</pre>
                {m.citations && m.citations.length > 0 && (
                  <div className="flex flex-wrap gap-1 mt-2">{m.citations.map((c) => <Badge key={c} tone="teal">{c}</Badge>)}</div>
                )}
                {m.confidence != null && <div className="text-[11px] text-muted mt-1">confidence {Math.round(m.confidence * 100)}%{m.degraded ? " · keyword search only (embeddings unavailable)" : ""}</div>}
              </div>
            </div>
          ))}
          {busy && <div className="text-sm text-muted animate-pulse">Searching the knowledge base…</div>}
        </div>
        <form className="flex gap-2 mt-4" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
          <input className="flex-1 border border-line rounded-lg px-3 py-2 text-sm" placeholder="Ask about stories, bugs, tests, the API or code…" value={q} onChange={(e) => setQ(e.target.value)} />
          <Btn type="submit" disabled={busy}>Ask</Btn>
        </form>
      </Card>
    </div>
  );
}
