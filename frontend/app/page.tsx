"use client";
// The home page: what is waiting for you, oldest first, one clear action each.
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { Empty, ErrorNote, PageHeader } from "./components/qf";
import { fmtDate } from "./lib/api";
import { useAuth } from "./lib/auth";
import { usePoll } from "./lib/usePoll";

function waiting(since: string): string {
  const hours = Math.floor((Date.now() - new Date(since).getTime()) / 3_600_000);
  if (!since || hours < 0) return "";
  if (hours < 1) return "just now";
  if (hours < 24) return `waiting ${hours} hour${hours > 1 ? "s" : ""}`;
  const days = Math.floor(hours / 24);
  return `waiting ${days} day${days > 1 ? "s" : ""}`;
}

export default function MyWork() {
  const { me } = useAuth();
  const { data: items, error } = usePoll<any[]>("/api/my-work", 5000, () => true);
  const { data: notices } = usePoll<any[]>("/api/notices", 15000, () => true);
  const { data: problems } = usePoll<any[]>("/api/problems", 30000, () => true);
  const count = items?.length ?? 0;

  return (
    <div>
      <PageHeader eyebrow={`Hello ${me?.display_name || me?.username || "there"}`} title="My work" kicker="Everything waiting for you, oldest first.">
        <Link href="/review" className={buttonVariants({ variant: "outline" })}>All approvals</Link>
      </PageHeader>
      <ErrorNote error={error} />
      {problems && problems.length > 0 && (
        <div role="alert" className="mb-6 rounded-2xl border border-rose/30 bg-rose-soft p-4 text-sm">
          <div className="font-extrabold text-rose">Something is wrong</div>
          <ul className="mt-2 space-y-2">
            {problems.map((x) => (
              <li key={`${x.kind}-${x.title}`}>
                <div className="font-semibold text-heading">{x.href ? <Link href={x.href} className="underline underline-offset-2">{x.title}</Link> : x.title}</div>
                <div className="wrap-anywhere text-muted-foreground">{x.detail}</div>
              </li>
            ))}
          </ul>
        </div>
      )}

      <section data-tour="my-work" className="qf-sidebar mb-6 overflow-hidden rounded-3xl p-5 text-sidebar-foreground ring-1 ring-sidebar-border sm:p-8">
        {!items ? <Skeleton className="h-32 w-full bg-sidebar-accent" /> : (
          <>
            <div className="flex items-end gap-5">
              <div className={cn("font-display text-[6rem] font-black leading-[0.8] tabular-nums sm:text-[8rem]", count ? "text-ember" : "text-teal")}>{count}</div>
              <div className="pb-1 font-display text-2xl font-extralight leading-tight text-sidebar-accent-foreground sm:text-4xl">
                {count === 0 ? <>nothing is<br />waiting for you</> : <>{count === 1 ? "thing needs" : "things need"}<br />you</>}
              </div>
            </div>
            {count === 0 ? (
              <p className="mt-6 text-sm">Stories assigned to you in Jira show up here. You can also <Link href="/stories" className="font-bold text-ember underline underline-offset-2">pick a story</Link> yourself.</p>
            ) : (
              <ol className="mt-6 grid gap-2">
                {items.map((i) => (
                  <li key={`${i.kind}-${i.href}-${i.title}`}>
                    <Link href={i.href} className="group flex flex-col gap-2 rounded-xl bg-sidebar-accent/70 px-4 py-3 ring-1 ring-sidebar-border transition-colors hover:bg-sidebar-accent sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                      <span className="min-w-0">
                        <span className="block text-sm font-bold text-sidebar-accent-foreground">{i.title}</span>
                        <span className="block wrap-anywhere text-sm">{i.detail}</span>
                        <span className="mt-1 flex flex-wrap items-center gap-2 text-xs text-sidebar-foreground/60">
                          {waiting(i.since)}
                          {i.due && <Badge variant={i.overdue ? "rose" : "gray"}>{i.overdue ? "overdue, was due " : "due "}{i.due}</Badge>}
                        </span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1 text-sm font-bold text-ember">{i.action}<ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" aria-hidden /></span>
                    </Link>
                  </li>
                ))}
              </ol>
            )}
          </>
        )}
      </section>

      <Card>
        <CardHeader><CardTitle>Notices</CardTitle></CardHeader>
        <CardContent>
          {!notices?.length ? <Empty>Nothing to report.</Empty> : (
            <ul className="space-y-2">
              {notices.slice(0, 8).map((n) => (
                <li key={n.id}>
                  <Link href={n.run_id ? `/runs/${n.run_id}` : "/triage"} className="block rounded-lg border px-3 py-2 transition-colors hover:border-ember/70 hover:bg-muted/50">
                    <div className="flex items-center gap-2"><Badge variant={n.kind === "flaky test" ? "amber" : "gray"}>{n.kind}</Badge><span className="text-xs text-muted-foreground">{fmtDate(n.created_at)}</span></div>
                    <div className="mt-1 wrap-anywhere text-sm font-semibold text-heading">{n.title}</div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
