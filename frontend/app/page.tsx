"use client";
// My work: the home page. What is waiting for this person, oldest first, one action each.
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorNote, PageHeader, SkeletonRows } from "./components/qf";
import { fmtDate, send } from "./lib/api";
import { useAuth } from "./lib/auth";
import { usePoll } from "./lib/usePoll";

export default function MyWork() {
  const { me } = useAuth();
  const { data, error, reload } = usePoll<any>("/api/work/mine", 8000, () => true);
  const items: any[] = [...(data?.items || [])].sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
  const notices: any[] = (data?.notices || []).filter((n: any) => !n.read);
  const today = new Date().toISOString().slice(0, 10);
  const read = async (id: string) => { await send(`/api/work/notices/${id}/read`).catch(() => {}); reload?.(); };

  return (
    <div className="space-y-5">
      <PageHeader eyebrow={`Hello ${me?.display_name || "there"}`} title="My work"
        kicker={data ? (items.length ? `${items.length} waiting for you, oldest first` : "Nothing is waiting for you") : "Loading your work"}>
        <Link href="/review" className={buttonVariants({ variant: "outline" })}>All approvals</Link>
      </PageHeader>
      <ErrorNote error={error} />
      {data?.problems?.map((p: any) => (
        <div key={p.text} role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose/30 bg-rose-soft px-4 py-3 text-sm text-rose">
          <span>{p.text}</span>{p.href && <Link href={p.href} className="font-bold underline">Look</Link>}
        </div>
      ))}

      <Card data-tour="needs-you"><CardHeader><CardTitle>To do</CardTitle></CardHeader><CardContent>
        {!data && !error ? <SkeletonRows rows={5} /> : !items.length ? (
          <Empty action={<Link href="/stories" className={buttonVariants({ size: "sm" })}>Open Stories</Link>}>Nothing is waiting for you.</Empty>
        ) : (
          <ul className="divide-y divide-border">
            {items.map((i) => (
              <li key={`${i.kind}-${i.id}`} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <div className="font-bold text-heading">{i.title}</div>
                  <div className="text-xs text-muted-foreground">
                    {i.detail}{i.assignee ? ` · ${i.assignee}` : ""}
                    {i.due_date && <Badge className="ml-2" variant={i.due_date < today ? "rose" : "gray"}>due {i.due_date}</Badge>}
                  </div>
                </div>
                <Link href={i.href} className={buttonVariants({ size: "sm" })}>{i.action || "Open"}<ArrowRight className="ml-1 size-4" aria-hidden /></Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent></Card>

      {notices.length > 0 && (
        <Card><CardHeader><CardTitle>{`Notices (${notices.length})`}</CardTitle></CardHeader><CardContent>
          <ul className="divide-y divide-border text-sm">
            {notices.map((n) => (
              <li key={n.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>{n.href ? <Link href={n.href} className="font-semibold text-primary underline underline-offset-2">{n.text}</Link> : n.text} <span className="text-xs text-muted-foreground">{fmtDate(n.ts)}</span></span>
                <Button size="sm" variant="ghost" onClick={() => read(n.id)}>Dismiss</Button>
              </li>
            ))}
          </ul>
        </CardContent></Card>
      )}
    </div>
  );
}
