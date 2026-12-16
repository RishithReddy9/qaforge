"use client";
import { ChevronDown, LogOut, Menu, Moon, Search, ShieldCheck, Sparkles, Sun, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useRef, useState } from "react";
import { Button, buttonVariants } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { useAuth } from "../lib/auth";
import { get, getWorkspace, setWorkspace } from "../lib/api";
import { APPROVAL_POLL_MS, PendingApprovals, type Approval } from "../lib/approvals";
import { ACTIVE_RUN_POLL_MS, ActiveRuns, terminateAllRuns, terminateRun, workflowLabel, type ActiveRun } from "../lib/runs";
import { useTheme } from "../lib/theme";
import { ToastProvider, useToast } from "../lib/toast";
import { usePoll } from "../lib/usePoll";
import CommandPalette from "./CommandPalette";
import PageReveal from "./PageReveal";
import Sidebar from "./Sidebar";
import WorkspaceSwitcher, { type WorkspaceChoice } from "./WorkspaceSwitcher";
import { Empty, ErrorNote, PageHeader } from "./qf";
import { FirstProjectSetup } from "../connections/FirstProjectSetup";
import { TourProvider, useTour } from "./Tour";

const PUBLIC = ["/login", "/setup"];
const WITHOUT_WORKSPACE = ["/account", "/connections", "/users"];

type WorkspaceState = { workspaces: WorkspaceChoice[]; active: string | null; can_manage: boolean };

function UserMenu() {
  const { me, logout } = useAuth();
  const { theme, setTheme, dark } = useTheme();
  const { start } = useTour();
  const router = useRouter();
  if (!me) return null;
  const tone = me.role === "admin" ? "bg-rose-soft text-rose" : me.role === "lead" ? "bg-primary-soft text-primary" : "bg-teal-soft text-teal";
  return (
    <div data-tour="user-menu">
      <DropdownMenu>
        <DropdownMenuTrigger className="flex shrink-0 items-center gap-2 rounded-full border bg-card py-1 pr-1 pl-1 transition-colors hover:bg-muted sm:pr-3" aria-label="Account menu">
          <span className="grid size-7 place-items-center rounded-full bg-primary text-xs font-extrabold text-primary-foreground">{(me.display_name || me.username).slice(0, 1).toUpperCase()}</span>
          <span className="hidden max-w-[140px] truncate text-sm font-semibold sm:block">{me.display_name || me.username}</span>
          <span className={cn("hidden rounded-full px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase sm:inline", tone)}>{me.role}</span>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" sideOffset={8} className="w-60">
          <div className="px-2 py-2">
            <div className="text-sm font-bold">{me.display_name || me.username}</div>
            <div className="text-xs text-muted-foreground">@{me.username} · {me.role}{me.mfa_enabled ? " · MFA on" : ""}</div>
          </div>
          <DropdownMenuSeparator />
          <DropdownMenuItem className="px-2 py-1.5" onClick={() => router.push("/account")}><ShieldCheck />Account and security</DropdownMenuItem>
          <DropdownMenuItem className="px-2 py-1.5" onClick={() => start("main")}><Sparkles />Take the tour</DropdownMenuItem>
          <DropdownMenuItem className="px-2 py-1.5" onClick={() => setTheme(dark ? "light" : "dark")}>
            {dark ? <Sun /> : <Moon />}{dark ? "Light mode" : "Dark mode"}{theme === "system" ? " (now following system)" : ""}
          </DropdownMenuItem>
          {me.auth_enabled && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem variant="destructive" className="px-2 py-1.5" onClick={async () => { await logout(); router.push("/login"); }}><LogOut />Sign out</DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

function ActiveRunsIndicator({ runs, path, onChanged }: { runs: ActiveRun[]; path: string; onChanged: () => void }) {
  const router = useRouter();
  const { toast } = useToast();
  if (!runs.length) return null;
  if (runs.length === 1) {
    const r = runs[0];
    const wait = r.status === "waiting_approval";
    const onRun = path === `/runs/${r.id}`;
    return (
      <Link href={`/runs/${r.id}`} title={`${r.subject} · ${workflowLabel(r.workflow)} (${r.status.replace(/_/g, " ")})`}
        className={cn("inline-flex h-9 shrink-0 items-center gap-2 rounded-full border px-3 text-xs font-semibold transition-colors",
          wait ? "border-amber/40 bg-amber-soft text-amber hover:border-amber" : "border-primary/30 bg-primary-soft text-primary hover:border-primary",
          onRun && "ring-2 ring-ember/40")}>
        <span className={cn("size-2 shrink-0 rounded-full qf-pulse", wait ? "bg-amber" : "bg-primary")} aria-hidden />
        <span className="font-mono">{r.subject}</span>
        <span className="hidden text-[11px] font-normal sm:inline">· {wait ? "needs you" : r.current_step || "running"}</span>
      </Link>
    );
  }
  const hasWaiting = runs.some((r) => r.status === "waiting_approval");
  const stopOne = async (e: React.MouseEvent, r: ActiveRun) => {
    e.preventDefault();
    e.stopPropagation();
    try {
      await terminateRun(r.id);
      toast(`Terminated ${r.subject}.`, "success");
      onChanged();
    } catch (err: any) { toast(err.message, "error"); }
  };
  const stopAll = async () => {
    if (!confirm(`Terminate all ${runs.length} active runs in this workspace?`)) return;
    try {
      const res = await terminateAllRuns();
      toast(`Terminated ${res.terminated} run${res.terminated === 1 ? "" : "s"}.`, "success");
      onChanged();
    } catch (err: any) { toast(err.message, "error"); }
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className={cn("inline-flex h-9 shrink-0 items-center gap-2 rounded-full border px-3 text-xs font-semibold transition-colors",
        hasWaiting ? "border-amber/40 bg-amber-soft text-amber hover:border-amber" : "border-primary/30 bg-primary-soft text-primary hover:border-primary")}>
        <span className={cn("size-2 shrink-0 rounded-full qf-pulse", hasWaiting ? "bg-amber" : "bg-primary")} aria-hidden />
        <span>{runs.length} active runs</span>
        <ChevronDown className="size-3.5 opacity-80" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={8} className="w-80">
        <div className="flex items-center justify-between px-2 py-1.5">
          <span className="font-mono text-[10px] uppercase tracking-widest text-muted-foreground">Active workflows</span>
          <button type="button" onClick={stopAll} className="text-[11px] font-semibold text-rose hover:underline">Terminate all</button>
        </div>
        <DropdownMenuSeparator />
        {runs.map((r) => {
          const wait = r.status === "waiting_approval";
          return (
            <DropdownMenuItem key={r.id} className="flex items-center justify-between gap-2 px-2 py-2" onClick={() => router.push(`/runs/${r.id}`)}>
              <span className={cn("size-2 shrink-0 rounded-full qf-pulse", wait ? "bg-amber" : "bg-primary")} aria-hidden />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold text-heading">{r.subject} · {workflowLabel(r.workflow)}</span>
                <span className="block truncate text-xs text-muted-foreground">{wait ? "waiting for approval" : `working: ${r.current_step || "running"}`}</span>
              </span>
              <button type="button" aria-label={`Terminate ${r.subject}`} title="Terminate run"
                onClick={(e) => stopOne(e, r)}
                className="rounded p-1 text-muted-foreground hover:bg-rose-soft hover:text-rose">
                <X className="size-3.5" aria-hidden />
              </button>
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const { toast } = useToast();
  const [drawer, setDrawer] = useState(false);
  const [palette, setPalette] = useState(false);
  const [workspace, setWorkspaceState] = useState<WorkspaceState | null>(null);
  const [workspaceError, setWorkspaceError] = useState("");
  const pending = usePoll<Approval[]>(workspace?.active ? "/api/approvals" : null, APPROVAL_POLL_MS, () => !document.hidden);
  const activeRuns = usePoll<ActiveRun[]>(workspace?.active ? "/api/runs?active=true&limit=20" : null, ACTIVE_RUN_POLL_MS, () => !document.hidden);
  const prevRuns = useRef<Map<string, ActiveRun>>(new Map());
  const prevWs = useRef<string | null>(null);

  useEffect(() => {
    const ws = workspace?.active ?? null;
    if (prevWs.current !== ws) {
      prevWs.current = ws;
      prevRuns.current = new Map();
    }
  }, [workspace?.active]);

  useEffect(() => {
    const list = activeRuns.data;
    if (!list) return;
    const next = new Map(list.map((r) => [r.id, r]));
    let becameWaiting = false;
    for (const r of list) {
      const prev = prevRuns.current.get(r.id);
      if (r.status === "waiting_approval" && (!prev || prev.status !== "waiting_approval")) becameWaiting = true;
    }
    if (becameWaiting) pending.reload?.();
    for (const [id, old] of prevRuns.current.entries()) {
      if (!next.has(id)) {
        pending.reload?.();
        if (path !== `/runs/${id}`) {
          get<any>(`/api/runs/${id}`).then((d) => {
            const st = d?.run?.status;
            if (!st || st === "running" || st === "waiting_approval" || st === "cancelled") return;
            toast(`${old.subject}: ${workflowLabel(old.workflow)} ${st}`, st === "failed" ? "error" : "success",
              { label: "Open run", run: () => router.push(`/runs/${id}`) });
          }).catch(() => {});
        }
      }
    }
    prevRuns.current = next;
  }, [activeRuns.data, path, router, toast]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    let current = true;
    const load = () => get<WorkspaceState>("/api/workspaces").then((state) => {
      if (!current) return;
      const remembered = getWorkspace();
      if (remembered && !state.workspaces.some((item) => item.key === remembered && item.configured)) setWorkspace("");
      setWorkspaceState(state);
      setWorkspaceError("");
    }).catch((error) => { if (current) setWorkspaceError(error.message); });
    load();
    window.addEventListener("qaforge:workspaces-changed", load);
    return () => { current = false; window.removeEventListener("qaforge:workspaces-changed", load); };
  }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((p) => !p); } };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-[100] focus:rounded focus:bg-card focus:p-2">Skip to content</a>
      <Sidebar open={drawer} onClose={() => setDrawer(false)} pending={workspace?.active ? pending.data?.length ?? 0 : 0} />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/80 px-4 backdrop-blur sm:px-6 lg:px-8">
          <Button variant="outline" size="icon" className="bg-card lg:hidden" aria-label="Open menu" onClick={() => setDrawer(true)}><Menu /></Button>
          <Button variant="outline" onClick={() => setPalette(true)} className="h-9 max-w-md min-w-0 flex-1 justify-start gap-2 overflow-hidden bg-card px-3 font-normal text-muted-foreground hover:border-ember/60">
            <Search aria-hidden /><span className="flex-1 truncate text-left">Search or jump to…</span>
            <kbd className="hidden rounded border bg-muted px-1.5 py-0.5 font-mono text-[10px] sm:block">Ctrl K</kbd>
          </Button>
          <div className="hidden flex-1 sm:block" />
          {workspace?.active && <ActiveRunsIndicator runs={activeRuns.data || []} path={path} onChanged={() => { activeRuns.reload(); pending.reload(); }} />}
          {workspace && <WorkspaceSwitcher list={workspace.workspaces} active={workspace.active} />}
          <UserMenu />
        </header>
        <main id="main" className="mx-auto w-full max-w-[1400px] min-w-0 flex-1 px-4 py-6 sm:px-6 sm:py-9 lg:px-8">
          <PageReveal key={path}>
            {workspace?.active || WITHOUT_WORKSPACE.includes(path)
              ? <PendingApprovals.Provider value={pending}><ActiveRuns.Provider value={activeRuns}>{children}</ActiveRuns.Provider></PendingApprovals.Provider>
              : workspaceError ? <ErrorNote error={workspaceError} />
              : !workspace ? <Skeleton className="h-24 w-full" />
              : path === "/" && workspace.can_manage && !workspace.workspaces.length ? <FirstProjectSetup /> : (
                <>
                  <PageHeader title={workspace.workspaces.some((item) => item.configured) ? "Choose a workspace" : "Configure a project"} />
                  {workspace.workspaces.some((item) => item.configured) ? <Empty>Select a workspace from the header to get started.</Empty>
                    : workspace.can_manage ? <Empty action={<Link href={workspace.workspaces.length ? "/connections#workspace" : "/connections"} className={buttonVariants()}>Open workspace setup</Link>}>
                      Choose the Jira project, Confluence space and GitHub repository.
                    </Empty> : <Empty>Ask an admin to configure a project and add you to its workspace.</Empty>}
                </>
              )}
          </PageReveal>
        </main>
      </div>
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </div>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const { ready, status, me } = useAuth();
  const path = usePathname();
  const router = useRouter();
  const isPublic = PUBLIC.includes(path);

  useEffect(() => {
    if (!ready || !status) return;
    if (status.needs_setup && path !== "/setup") { router.replace("/setup"); return; }
    if (!status.auth_enabled) { if (isPublic) router.replace("/"); return; }
    if (!me || me.stage !== "active") { if (!isPublic) router.replace(`/login${path && path !== "/" ? `?next=${encodeURIComponent(path)}` : ""}`); return; }
    if (me.must_change_password && path !== "/account") router.replace("/account?force=1");
    else if (isPublic) router.replace("/");
  }, [ready, status, me, path, isPublic, router]);

  if (!ready) return <div className="grid min-h-screen place-items-center"><Skeleton className="h-10 w-40" /></div>;
  if (isPublic) return <ToastProvider>{children}</ToastProvider>;
  if (status?.auth_enabled && (!me || me.stage !== "active")) return <div className="grid min-h-screen place-items-center text-sm text-muted-foreground">Redirecting to sign in…</div>;
  return (
    <ToastProvider>
      <TourProvider><Frame>{children}</Frame></TourProvider>
    </ToastProvider>
  );
}
