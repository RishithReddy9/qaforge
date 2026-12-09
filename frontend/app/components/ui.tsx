"use client";
import { ReactNode, useEffect, useRef } from "react";

export function Card({ title, actions, children, className = "", tour }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; tour?: string }) {
  return (
    <section data-tour={tour} className={`bg-white border border-line rounded-xl ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4 sm:px-5 pt-4 pb-2">
          <h2 className="text-[15px] font-semibold text-navy">{title}</h2>
          <div className="flex flex-wrap gap-2">{actions}</div>
        </header>
      )}
      <div className="px-4 sm:px-5 pb-5 pt-1">{children}</div>
    </section>
  );
}

export function Skeleton({ className = "h-4 w-full" }: { className?: string }) {
  return <div aria-hidden className={`qf-skeleton ${className}`} />;
}

export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return <div className="space-y-2.5 py-2" role="status" aria-label="Loading">{Array.from({ length: rows }, (_, i) => <Skeleton key={i} className={`h-5 ${i % 2 ? "w-5/6" : "w-full"}`} />)}</div>;
}

/** Circular score with a tick at the pass mark, in the style of Lighthouse. */
export function ScoreRing({ value, threshold, size = 150, label = "score" }: { value: number; threshold?: number; size?: number; label?: string }) {
  const r = size / 2 - 10, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, value));
  const ok = threshold === undefined ? v >= 80 : v >= threshold;
  const color = ok ? "var(--color-teal)" : v >= (threshold ?? 80) - 15 ? "var(--color-amber)" : "var(--color-rose)";
  const tick = ((threshold ?? 0) / 100) * 2 * Math.PI;
  return (
    <div className="relative inline-grid place-items-center" style={{ width: size, height: size }} role="img" aria-label={`${label} ${v} out of 100${threshold !== undefined ? `, pass mark ${threshold}` : ""}`}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--color-line)" strokeWidth="10" />
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={color} strokeWidth="10" strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - v / 100)} style={{ transition: "stroke-dashoffset .8s ease" }} />
        {threshold !== undefined && (
          <line x1={size / 2 + (r - 9) * Math.cos(tick)} y1={size / 2 + (r - 9) * Math.sin(tick)} x2={size / 2 + (r + 9) * Math.cos(tick)} y2={size / 2 + (r + 9) * Math.sin(tick)}
            stroke="var(--color-navy)" strokeWidth="3" strokeLinecap="round" className="dark:stroke-white" />
        )}
      </svg>
      <div className="absolute text-center">
        <div className="text-4xl font-semibold" style={{ color }}>{Math.round(v)}</div>
        <div className="text-[11px] uppercase tracking-wide text-muted">{threshold !== undefined ? `pass ${threshold}` : label}</div>
      </div>
    </div>
  );
}

const TONES: Record<string, string> = {
  teal: "bg-teal-soft text-teal",
  indigo: "bg-indigo-soft text-indigo",
  amber: "bg-amber-soft text-amber",
  rose: "bg-rose-soft text-rose",
  gray: "bg-canvas text-muted border border-line",
  navy: "bg-navy text-white",
};

export function Badge({ children, tone = "gray", title }: { children: ReactNode; tone?: keyof typeof TONES | string; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${TONES[tone] || TONES.gray}`}>
      {children}
    </span>
  );
}

export function statusTone(s?: string): string {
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
  return <Badge tone={statusTone(s)}>{(s || "—").replace(/_/g, " ")}</Badge>;
}

export function Btn({ children, onClick, kind = "primary", disabled, type = "button", small }: {
  children: ReactNode; onClick?: () => void; kind?: "primary" | "secondary" | "danger" | "ghost"; disabled?: boolean; type?: "button" | "submit"; small?: boolean;
}) {
  const k = {
    primary: "bg-indigo text-white hover:bg-[#3343a0]",
    secondary: "bg-white text-navy border border-line hover:bg-canvas",
    danger: "bg-white text-rose border border-rose/40 hover:bg-rose-soft",
    ghost: "text-indigo hover:bg-indigo-soft",
  }[kind];
  return (
    <button type={type} disabled={disabled} onClick={onClick}
      className={`${k} ${small ? "px-2.5 py-1 text-xs" : "px-3.5 py-1.5 text-sm"} rounded-lg font-medium transition disabled:opacity-40 disabled:cursor-not-allowed`}>
      {children}
    </button>
  );
}

export function Stat({ label, value, hint, tone = "navy" }: { label: string; value: ReactNode; hint?: string; tone?: string }) {
  const color = { navy: "text-navy", teal: "text-teal", amber: "text-amber", rose: "text-rose", indigo: "text-indigo" }[tone] || "text-navy";
  return (
    <div className="bg-white border border-line rounded-xl px-4 py-3">
      <div className="text-[11px] uppercase tracking-wide text-muted font-medium">{label}</div>
      <div className={`text-2xl font-semibold mt-1 ${color}`}>{value}</div>
      {hint && <div className="text-xs text-muted mt-0.5">{hint}</div>}
    </div>
  );
}

export function PageHeader({ title, kicker, children, tour }: { title: ReactNode; kicker?: string; children?: ReactNode; tour?: string }) {
  return (
    <div data-tour={tour} className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3 mb-5 sm:mb-6">
      <div className="min-w-0">
        {kicker && <div className="text-[11px] font-semibold uppercase tracking-wider text-teal">{kicker}</div>}
        <h1 className="font-semibold text-navy mt-0.5">{title}</h1>
      </div>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="text-sm text-muted py-8 text-center">
      <div className="mx-auto mb-2 h-9 w-9 rounded-full bg-canvas border border-line grid place-items-center text-base" aria-hidden>∅</div>
      <div>{children}</div>
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function Json({ data, max = 320 }: { data: unknown; max?: number }) {
  return (
    <pre className="text-[11px] leading-snug bg-canvas border border-line rounded-lg p-3 overflow-auto" style={{ maxHeight: max }}>
      {JSON.stringify(data, null, 2)}
    </pre>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <div className="mb-4 rounded-lg border border-rose/30 bg-rose-soft text-rose text-sm px-4 py-2">
      Can&apos;t reach the QAForge API ({error}). Is the backend running on port 8000?
    </div>
  );
}

export function Table({ head, children }: { head: ReactNode[]; children: ReactNode }) {
  const ref = useRef<HTMLTableElement>(null);
  // On a phone each row becomes a card; give every cell the name of its column (re-run after every render).
  useEffect(() => {
    const labels = Array.from(ref.current?.querySelectorAll("thead th") ?? []).map((h) => (h.textContent || "").trim());
    ref.current?.querySelectorAll("tbody tr").forEach((tr) => Array.from(tr.children).forEach((td, i) => (td as HTMLElement).setAttribute("data-label", labels[i] ?? "")));
  });
  return (
    <div className="overflow-x-auto">
      <table ref={ref} className="qf-stack w-full text-sm">
        <thead>
          <tr className="text-left text-[11px] uppercase tracking-wide text-muted border-b border-line">
            {head.map((h, i) => <th key={i} className="py-2 pr-3 font-medium">{h}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  );
}
