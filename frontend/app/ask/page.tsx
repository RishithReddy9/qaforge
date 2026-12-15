"use client";
import { SendHorizontal } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { send } from "../lib/api";
import { PageHeader } from "../components/qf";

type Source = { id: string; title: string; type: string };
type AskResponse = {
  answer: string;
  citations?: string[];
  sources?: Source[];
  confidence?: number;
  degraded?: boolean;
};
type Msg = Omit<AskResponse, "answer"> & { role: "user" | "assistant"; text: string };
const SUGGESTIONS = [
  "What do the story acceptance criteria say to test?",
  "Which edge cases do the existing test cases cover?",
  "What validation rules in the code should I test?",
  "How do the automated tests exercise this application?",
];

export default function Ask() {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const transcript = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const chat = transcript.current;
    if (chat) chat.scrollTop = chat.scrollHeight;
  }, [msgs, busy]);

  const ask = async (draft: string) => {
    const question = draft.trim();
    if (!question || busy) return;
    setMsgs((m) => [...m, { role: "user", text: question }]);
    setQ("");
    setBusy(true);
    try {
      const { answer, citations, sources, confidence, degraded } = await send<AskResponse>("/api/ask", { question });
      setMsgs((m) => [...m, { role: "assistant", text: answer, citations, sources, confidence, degraded }]);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not load an answer.";
      setMsgs((m) => [...m, { role: "assistant", text: message }]);
    } finally { setBusy(false); }
  };

  return (
    <div className="max-w-3xl">
      <PageHeader title="Ask-QA" kicker="Answers only from your team's stories, bugs, test cases, docs, API spec and code, with citations." eyebrow="Team knowledge assistant" />
      <Card>
        <CardContent className="pt-4">
          <div ref={transcript} role="log" aria-label="Ask-QA conversation" className="min-h-[300px] max-h-[58dvh] space-y-4 overflow-y-auto pr-2">
            {msgs.length === 0 && (
              <div className="text-sm text-muted-foreground">
                Try one of these:
                <div className="mt-3 flex flex-wrap gap-2">{SUGGESTIONS.map((s) => <Button key={s} variant="outline" size="sm" className="rounded-full font-normal" onClick={() => ask(s)}>{s}</Button>)}</div>
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={cn("flex flex-col gap-1", m.role === "user" ? "items-end" : "items-start")}>
                <div className="px-1 text-xs font-medium text-muted-foreground">{m.role === "user" ? "You" : "Ask-QA"}</div>
                <div className={cn("min-w-0 max-w-[90%] rounded-2xl px-4 py-2.5 text-sm", m.role === "user" ? "bg-primary text-primary-foreground" : "border bg-muted")}>
                  <div className="whitespace-pre-wrap break-words">{m.text}</div>
                  {m.citations && m.citations.length > 0 && (
                    <div className="mt-3 border-t pt-2">
                      <div className="mb-1 text-xs font-medium text-muted-foreground">Citations</div>
                      <ul className="flex flex-wrap gap-1" aria-label="Citations for this answer">
                        {[...new Set(m.citations)].map((id) => (
                          <li key={id} className="min-w-0 max-w-full">
                            <Badge variant="teal" className="h-auto max-w-full whitespace-normal break-all" title={m.sources?.find((source) => source.id === id)?.title}>
                              {id}
                            </Badge>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {m.confidence != null && <div className="mt-1 font-mono text-[11px] text-muted-foreground">confidence {Math.round(m.confidence * 100)}%{m.degraded ? " · keyword search only (embeddings unavailable)" : ""}</div>}
                </div>
              </div>
            ))}
            {busy && <div className="motion-safe:animate-pulse text-sm text-muted-foreground">Searching the knowledge base…</div>}
          </div>
          <form className="mt-4 flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
            <Textarea className="min-h-10 resize-y" rows={2} aria-label="Your question"
              placeholder="Ask about stories, bugs, tests, the API or code…"
              value={q} onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  ask(q);
                }
              }} />
            <Button type="submit" size="lg" className="h-10" disabled={busy || !q.trim()}><SendHorizontal aria-hidden />Ask</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
