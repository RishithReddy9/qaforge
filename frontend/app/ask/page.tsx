"use client";
import { SendHorizontal } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { send } from "../lib/api";
import { PageHeader } from "../components/qf";

type Msg = { role: "user" | "assistant"; text: string; citations?: string[]; sources?: any[]; confidence?: number; degraded?: boolean; evaluationId?: string; helpful?: boolean; feedbackError?: string };
const SUGGESTIONS = ["What has broken here before?", "Which stories have no test cases?", "How do we test sign-in?", "What changed recently?"];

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
      setMsgs((m) => [...m, { role: "assistant", text: r.answer, citations: r.citations, sources: r.sources, confidence: r.confidence, degraded: r.degraded, evaluationId: r.evaluation_id }]);
    } catch (e: any) {
      setMsgs((m) => [...m, { role: "assistant", text: `Error: ${e.message}` }]);
    } finally { setBusy(false); }
  };

  const rate = async (id: string, helpful: boolean) => {
    try {
      await send(`/api/ask/${id}/feedback`, { helpful }, "PUT");
      setMsgs((current) => current.map((m) => m.evaluationId === id ? { ...m, helpful, feedbackError: undefined } : m));
    } catch (error) {
      const feedbackError = error instanceof Error ? error.message : "Could not save feedback.";
      setMsgs((current) => current.map((m) => m.evaluationId === id ? { ...m, feedbackError } : m));
    }
  };

  return (
    <div className="max-w-3xl">
      <PageHeader title="Ask-QA" kicker="Answers only from your team's stories, bugs, test cases, docs, API spec and code, with citations." eyebrow="Team knowledge assistant" />
      <Card>
        <CardContent className="pt-4">
          <div className="min-h-[300px] space-y-4">
            {msgs.length === 0 && (
              <div className="text-sm text-muted-foreground">
                Try one of these:
                <div className="mt-3 flex flex-wrap gap-2">{SUGGESTIONS.map((s) => <Button key={s} variant="outline" size="sm" className="rounded-full font-normal" onClick={() => ask(s)}>{s}</Button>)}</div>
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={m.role === "user" ? "text-right" : ""}>
                <div className={cn("inline-block max-w-[90%] rounded-2xl px-4 py-2.5 text-left text-sm", m.role === "user" ? "bg-primary text-primary-foreground" : "border bg-muted")}>
                  <pre className="font-sans whitespace-pre-wrap">{m.text}</pre>
                  {m.citations && m.citations.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">{m.citations.map((c) => <Badge key={c} variant="teal">{c}</Badge>)}</div>
                  )}
                  {m.confidence != null && <div className="mt-1 font-mono text-[11px] text-muted-foreground">confidence {Math.round(m.confidence * 100)}%{m.degraded ? " · keyword search only (embeddings unavailable)" : ""}</div>}
                  {m.evaluationId && <div className="mt-2 flex flex-wrap gap-2">
                    <Button size="xs" variant="outline" aria-pressed={m.helpful === true} onClick={() => rate(m.evaluationId!, true)}>Helpful</Button>
                    <Button size="xs" variant="outline" aria-pressed={m.helpful === false} onClick={() => rate(m.evaluationId!, false)}>Unhelpful</Button>
                    {m.feedbackError && <span role="alert" className="text-sm text-rose">{m.feedbackError}</span>}
                  </div>}
                </div>
              </div>
            ))}
            {busy && <div className="animate-pulse text-sm text-muted-foreground">Searching the knowledge base…</div>}
          </div>
          <form className="mt-4 flex gap-2" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
            <Input className="h-10" aria-label="Your question" placeholder="Ask about stories, bugs, tests, the API or code…" value={q} onChange={(e) => setQ(e.target.value)} />
            <Button type="submit" size="lg" className="h-10" disabled={busy}><SendHorizontal aria-hidden />Ask</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
