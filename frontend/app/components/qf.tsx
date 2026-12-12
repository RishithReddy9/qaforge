"use client";
// App-specific building blocks that have no shadcn/ui equivalent (a verdict banner, a big-number stat, a page header, a score ring).
// Everything generic (Card, Button, Badge, Table, Tabs, Input...) is used straight from components/ui.
import { AlertCircle, Inbox } from "lucide-react";
import { ReactNode, useEffect, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Empty as ShadEmpty, EmptyContent, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return <div className="space-y-2.5 py-2" role="status" aria-label="Loading">{Array.from({ length: rows }, (_, i) => <Skeleton key={i} aria-hidden className={`h-5 ${i % 2 ? "w-5/6" : "w-full"}`} />)}</div>;
}

type Tone = "ok" | "warn" | "bad" | "primary";
const RING: Record<Tone, string> = { ok: "stroke-teal text-teal", warn: "stroke-amber text-amber", bad: "stroke-rose text-rose", primary: "stroke-primary text-primary" };

/** Circular score with a tick at the pass mark. Fixed viewBox, sized by the wrapper class; draws itself on mount. */
export function ScoreRing({ value, threshold, label = "score", className = "size-40" }: { value: number; threshold?: number; label?: string; className?: string; size?: number }) {
  const S = 150, r = S / 2 - 10, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, value));
  const pass = threshold ?? 80;
  const tone: Tone = v >= pass ? "ok" : v >= pass - 15 ? "warn" : "bad";
  const [drawn, setDrawn] = useState(0);
  useEffect(() => { const t = requestAnimationFrame(() => setDrawn(v)); return () => cancelAnimationFrame(t); }, [v]);
  // the svg is rotated -90deg so 0 is at the top; the tick is drawn in the same rotated space
  const a = ((threshold ?? 0) / 100) * 2 * Math.PI;
  return (
    <div className={cn("relative inline-grid place-items-center", className)} role="img" aria-label={`${label} ${v} out of 100${threshold !== undefined ? `, pass mark ${threshold}` : ""}`}>
      <svg viewBox={`0 0 ${S} ${S}`} className="size-full -rotate-90">
        <circle cx={S / 2} cy={S / 2} r={r} fill="none" strokeWidth="10" className="stroke-border" />
        <circle cx={S / 2} cy={S / 2} r={r} fill="none" strokeWidth="10" strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - drawn / 100)}
          className={cn("transition-[stroke-dashoffset] duration-1000 ease-out", RING[tone])} />
        {threshold !== undefined && (
          <line x1={S / 2 + (r - 9) * Math.cos(a)} y1={S / 2 + (r - 9) * Math.sin(a)} x2={S / 2 + (r + 9) * Math.cos(a)} y2={S / 2 + (r + 9) * Math.sin(a)}
            strokeWidth="3" strokeLinecap="round" className="stroke-foreground" />
        )}
      </svg>
      <div className="absolute text-center">
        <div className={cn("font-display text-5xl font-extrabold leading-none tabular-nums", RING[tone].split(" ")[1])}>{Math.round(v)}</div>
        <div className="mt-1 font-mono text-[10px] uppercase tracking-widest text-muted-foreground">{threshold !== undefined ? `pass ${threshold}` : label}</div>
      </div>
    </div>
  );
}

export type BadgeTone = "teal" | "indigo" | "amber" | "rose" | "gray" | "navy";

export function statusTone(s?: string): BadgeTone {
  switch (s) {
    case "completed": case "published": case "approved": case "passed": case "filed": case "actioned": case "ok": case "answered": case "proposed":
      return "teal";
    case "running": case "triaged": case "validated": case "draft": case "edited":
      return "indigo";
    case "waiting_approval": case "pending": case "needs_human": case "flaky": case "flagged":
      return "amber";
    case "failed": case "rejected": case "error": case "product_bug": case "blocked":
      return "rose";
    default:
      return "gray";
  }
}

export function Status({ s }: { s?: string }) {
  return <Badge variant={statusTone(s)}>{(s || "—").replace(/_/g, " ")}</Badge>;
}

const STAT_TONE: Record<string, string> = { navy: "text-heading", teal: "text-teal", amber: "text-amber", rose: "text-rose", indigo: "text-primary" };

/** A number you can read from across the room: Fraunces 800 over a tiny mono label. */
export function Stat({ label, value, hint, tone = "navy", big }: { label: string; value: ReactNode; hint?: string; tone?: string; big?: boolean }) {
  const long = typeof value === "string" && value.length > 9; // a phrase, not a number: keep it inside the tile
  return (
    <div className={cn("h-full rounded-xl bg-card px-4 py-3.5 shadow-xs ring-1 ring-foreground/10 transition-shadow group-hover:shadow-md", big && "flex flex-col justify-between px-5 py-5")}>
      <div className="font-mono text-[10px] font-medium uppercase tracking-widest text-muted-foreground">{label}</div>
      <div>
        <div className={cn("font-display font-extrabold leading-none tabular-nums", big ? "mt-6 text-[6rem] sm:text-[9rem]" : long ? "mt-1.5 text-xl leading-tight sm:text-2xl" : "mt-1.5 text-3xl sm:text-4xl", STAT_TONE[tone] || STAT_TONE.navy)}>{value}</div>
        {hint && <div className="mt-2 text-xs text-muted-foreground">{hint}</div>}
      </div>
    </div>
  );
}

const METER: Record<string, string> = { ok: "[&_[data-slot=progress-indicator]]:bg-teal", warn: "[&_[data-slot=progress-indicator]]:bg-amber", bad: "[&_[data-slot=progress-indicator]]:bg-rose", primary: "[&_[data-slot=progress-indicator]]:bg-primary" };

/** A horizontal meter (shadcn Progress). `label` is the accessible name. */
export function Meter({ value, tone = "primary", label, className }: { value: number; tone?: Tone; label: string; className?: string }) {
  return (
    <Progress value={Math.max(0, Math.min(100, value))} aria-label={label} className={cn("gap-0 [&_[data-slot=progress-track]]:h-2 [&_[data-slot=progress-indicator]]:duration-700", METER[tone], className)} />
  );
}

/** Tiny trend line for a metric's history (oldest to newest). Dashed line = threshold. Colour says whether the latest point passes. */
export function Sparkline({ values, threshold, tone = "primary", label, className }: { values: number[]; threshold?: number | null; tone?: Tone; label: string; className?: string }) {
  const W = 120, H = 32, P = 4;
  const all = [...values, ...(threshold != null ? [threshold] : [])];
  let lo = Math.min(...all), hi = Math.max(...all);
  if (hi - lo < 0.02) { lo -= 0.01; hi += 0.01; }
  const x = (i: number) => (values.length === 1 ? W / 2 : P + (i * (W - 2 * P)) / (values.length - 1));
  const y = (v: number) => H - P - ((v - lo) / (hi - lo)) * (H - 2 * P);
  const pts = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const last = values.length - 1;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={cn("h-8 w-28 shrink-0 overflow-visible", RING[tone].split(" ")[1], className)} role="img" aria-label={label}>
      {threshold != null && <line x1={P} x2={W - P} y1={y(threshold)} y2={y(threshold)} strokeWidth="1" strokeDasharray="3 3" className="stroke-muted-foreground/60" />}
      {values.length > 1 && <polyline points={pts} fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="stroke-current" />}
      <circle cx={x(last)} cy={y(values[last])} r="3" className="fill-current" />
    </svg>
  );
}

const VERDICT: Record<Tone, string> = {
  ok: "from-teal-soft to-card text-teal border-teal/30",
  warn: "from-amber-soft to-card text-amber border-amber/30",
  bad: "from-rose-soft to-card text-rose border-rose/30",
  primary: "from-primary-soft to-card text-primary border-primary/20",
};

/** The one-glance answer a Trust page leads with: a status word, a sentence, and optional detail on the right. */
export function Verdict({ tone, word, children, aside, tour }: { tone: Tone; word: ReactNode; children?: ReactNode; aside?: ReactNode; tour?: string }) {
  return (
    <section data-tour={tour} className={cn("mb-6 flex flex-wrap items-center justify-between gap-x-8 gap-y-4 rounded-2xl border bg-gradient-to-br px-5 py-5 sm:px-7 sm:py-6", VERDICT[tone])}>
      <div className="min-w-0">
        <div className="font-display text-5xl font-extrabold leading-none tracking-tight sm:text-7xl">{word}</div>
        {children && <div className="mt-3 max-w-xl text-sm text-foreground/80">{children}</div>}
      </div>
      {aside && <div className="flex flex-wrap gap-x-8 gap-y-3 text-foreground">{aside}</div>}
    </section>
  );
}

/** `eyebrow` is the small ember label above the title. A short `kicker` ("Dashboard") is used as the eyebrow too; a longer one reads as the lede under the title. */
export function PageHeader({ title, kicker, eyebrow, children, tour }: { title: ReactNode; kicker?: string; eyebrow?: string; children?: ReactNode; tour?: string }) {
  const label = eyebrow ?? (kicker && kicker.length <= 28 ? kicker : undefined);
  const lede = kicker && kicker !== label ? kicker : undefined;
  return (
    <div data-tour={tour} className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-4 sm:mb-8">
      <div className="min-w-0 max-w-3xl">
        {label && <div className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-ember-ink">{label}</div>}
        <h1 className="mt-1 font-display text-4xl font-extralight leading-[1.02] tracking-tight sm:text-6xl">{title}</h1>
        {lede && <p className="mt-3 max-w-2xl text-sm text-muted-foreground sm:text-[15px]">{lede}</p>}
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </div>
  );
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <ShadEmpty className="border-0 py-8">
      <EmptyHeader>
        <EmptyMedia variant="icon"><Inbox aria-hidden /></EmptyMedia>
        <EmptyTitle className="text-sm font-normal text-muted-foreground">{children}</EmptyTitle>
      </EmptyHeader>
      {action && <EmptyContent>{action}</EmptyContent>}
    </ShadEmpty>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  const message = /^(failed to fetch|networkerror|load failed|network request failed)\b/i.test(error)
    ? "Could not connect to QAForge. Try refreshing the page." : error;
  return (
    <Alert variant="destructive" className="mb-4 border-rose/30 bg-rose-soft">
      <AlertCircle aria-hidden />
      <AlertDescription className="text-rose">{message}</AlertDescription>
    </Alert>
  );
}

export function Json({ data, max = 320 }: { data: unknown; max?: number }) {
  const h = max <= 160 ? "max-h-36" : max <= 220 ? "max-h-52" : "max-h-80";
  return (
    <pre className={cn("overflow-auto rounded-lg border bg-muted p-3 font-mono text-[11px] leading-snug", h)}>
      {JSON.stringify(data, null, 2)}
    </pre>
  );
}
