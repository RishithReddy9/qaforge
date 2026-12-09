"use client";
import { createContext, ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "../lib/auth";

type Step = { target?: string; route?: string; title: string; body: string };
export const TOURS: Record<string, { label: string; steps: Step[] }> = {
  main: { label: "Welcome tour", steps: [
    { title: "Welcome to QAForge", body: "QAForge turns Jira stories into tests, runs them, triages failures and checks a change before release. A person approves every step that matters. This tour takes about a minute, and you can skip it any time." },
    { target: "sidebar", route: "/", title: "Your journey, left to right", body: "The menu follows the work: Plan, Test & triage, Release, then Admin. Hover any item for a one-line description." },
    { target: "needs-you", route: "/", title: "Needs you", body: "Anything waiting for a person shows up here first: approvals, failed tests and setup that isn't finished." },
    { target: "checklist", route: "/", title: "Getting started", body: "Four steps from a fresh install to your first approved change. Each one links to the right page." },
    { target: "nav-review", title: "Review queue", body: "Agents never act alone. Generated tests, patches and pull requests wait here until you approve or reject them. Press J and K to move, A to approve, R to reject." },
    { target: "nav-gate", title: "Release gate", body: "Before a change goes to production QAForge gives it a score and lists blockers. Leads and admins can override with a written reason, and a second person has to agree." },
    { target: "user-menu", title: "Your account", body: "Your role decides which approvals you can give. Set up MFA, change your password and replay this tour from here. Press Ctrl+K anywhere to search." },
  ] },
  gate: { label: "Release gate tour", steps: [
    { target: "gate-form", route: "/release-gate", title: "Pick a change", body: "Choose the repository and the commit or branch you want to ship." },
    { target: "gate-score", title: "The score", body: "Higher is safer. The ring shows your score and the pass mark. The score is computed by rules, not guessed." },
    { target: "gate-factors", title: "Why that score", body: "Each bar is one factor: what changed, how risky those areas are, test coverage and history." },
    { target: "gate-blockers", title: "Blockers and override", body: "Blockers stop a release. An override needs a role, a reason and a second approver." },
  ] },
  triage: { label: "Triage tour", steps: [
    { target: "triage-board", route: "/triage", title: "Failures, classified", body: "Each failed test is labelled as a product bug, a test problem or an environment issue." },
    { target: "triage-actions", title: "Next step", body: "Raise a defect, ask for a self-healing patch, or mark fixed to queue a retest. Anything that changes code waits for approval." },
  ] },
  review: { label: "Review tour", steps: [
    { target: "review-list", route: "/review", title: "Your approvals", body: "Open an item to see exactly what the agent wants to do. Use the keyboard: J/K move, A approve, R reject." },
  ] },
};

type Ctx = { start: (id?: string) => void; active: boolean };
const TourCtx = createContext<Ctx>({ start: () => {}, active: false });
export const useTour = () => useContext(TourCtx);
const seenKey = (u: string, id: string) => `qaforge.tour.${id}.${u}`;

export function TourProvider({ children }: { children: ReactNode }) {
  const { me } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const [id, setId] = useState<string | null>(null);
  const [i, setI] = useState(0);
  const [rect, setRect] = useState<DOMRect | null>(null);
  const tour = id ? TOURS[id] : null;
  const step = tour?.steps[i];

  const finish = useCallback((mark = true) => {
    if (id && me && mark) try { localStorage.setItem(seenKey(me.username, id), "1"); } catch { /* ignore */ }
    setId(null); setI(0); setRect(null);
  }, [id, me]);

  const start = useCallback((tid = "main") => { setI(0); setId(tid); }, []);

  // first sign-in: offer the main tour once per user
  useEffect(() => {
    if (!me || me.stage !== "active" || me.must_change_password || path !== "/") return;
    let seen = "1";
    try { seen = localStorage.getItem(seenKey(me.username, "main")) || ""; } catch { /* ignore */ }
    if (!seen) { const t = setTimeout(() => start("main"), 900); return () => clearTimeout(t); }
  }, [me, path, start]);

  // navigate to the step's page if needed
  useEffect(() => { if (step?.route && step.route !== path) router.push(step.route); }, [step, path, router]);

  const measure = useCallback(() => {
    if (!step?.target) { setRect(null); return; }
    const el = document.querySelector(`[data-tour="${step.target}"]`) as HTMLElement | null;
    if (!el || el.offsetParent === null && getComputedStyle(el).position !== "fixed") { setRect(null); return; }
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    setRect(el.getBoundingClientRect());
  }, [step]);

  useLayoutEffect(() => {
    if (!step) return;
    const t = setTimeout(measure, 250);
    const on = () => { const el = step.target ? document.querySelector(`[data-tour="${step.target}"]`) : null; setRect(el ? el.getBoundingClientRect() : null); };
    window.addEventListener("resize", on); window.addEventListener("scroll", on, true);
    return () => { clearTimeout(t); window.removeEventListener("resize", on); window.removeEventListener("scroll", on, true); };
  }, [step, path, measure]);

  useEffect(() => {
    if (!tour) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") finish();
      else if (e.key === "ArrowRight") setI((n) => Math.min(tour.steps.length - 1, n + 1));
      else if (e.key === "ArrowLeft") setI((n) => Math.max(0, n - 1));
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [tour, finish]);

  const last = tour ? i === tour.steps.length - 1 : false;
  const pad = 6;
  const vw = typeof window !== "undefined" ? window.innerWidth : 1000;
  const vh = typeof window !== "undefined" ? window.innerHeight : 800;
  const cardW = Math.min(360, vw - 24);
  let cardStyle: React.CSSProperties = { left: (vw - cardW) / 2, top: vh / 2 - 110, width: cardW };
  if (rect) {
    const below = rect.bottom + 14 + 200 < vh;
    const left = Math.max(12, Math.min(vw - cardW - 12, rect.left));
    cardStyle = { width: cardW, left, top: below ? rect.bottom + 14 : Math.max(12, rect.top - 14 - 200) };
    if (vw >= 1024 && rect.right + cardW + 24 < vw && rect.height > vh * 0.6) cardStyle = { width: cardW, left: rect.right + 14, top: 80 };
  }

  return (
    <TourCtx.Provider value={{ start, active: !!tour }}>
      {children}
      {tour && step && (
        <div className="fixed inset-0 z-[90]" role="dialog" aria-modal="true" aria-label={tour.label}>
          {rect ? (
            <div className="absolute rounded-xl pointer-events-none transition-all duration-300 qf-pulse"
              style={{ left: rect.left - pad, top: rect.top - pad, width: rect.width + pad * 2, height: rect.height + pad * 2, boxShadow: "0 0 0 9999px rgba(10,15,30,.62)" }} />
          ) : <div className="absolute inset-0 bg-[rgba(10,15,30,.62)]" />}
          <div className="absolute bg-white border border-line rounded-2xl shadow-lg p-4 qf-pop" style={cardStyle}>
            <div className="flex items-center justify-between mb-1">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-teal">{tour.label} · {i + 1} of {tour.steps.length}</span>
              <button onClick={() => finish()} className="text-xs text-muted hover:text-ink underline">Skip tour</button>
            </div>
            <h3 className="text-[15px] font-semibold text-navy">{step.title}</h3>
            <p className="text-sm text-ink mt-1 leading-relaxed">{step.body}</p>
            <div className="flex items-center justify-between mt-3.5">
              <div className="flex gap-1" aria-hidden>{tour.steps.map((_, n) => <span key={n} className={`h-1.5 rounded-full transition-all ${n === i ? "w-4 bg-indigo" : "w-1.5 bg-line"}`} />)}</div>
              <div className="flex gap-2">
                {i > 0 && <button className="px-3 py-1.5 text-sm rounded-lg border border-line text-ink hover:bg-canvas" onClick={() => setI(i - 1)}>Back</button>}
                <button autoFocus className="px-3.5 py-1.5 text-sm rounded-lg bg-indigo text-white font-medium hover:opacity-90" onClick={() => (last ? finish() : setI(i + 1))}>{last ? "Done" : i === 0 ? "Start" : "Next"}</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </TourCtx.Provider>
  );
}
