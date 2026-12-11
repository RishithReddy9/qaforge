"use client";
import { LogOut, Menu, Moon, Search, ShieldCheck, Sparkles, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useTheme } from "../lib/theme";
import { ToastProvider } from "../lib/toast";
import CommandPalette from "./CommandPalette";
import OversightNav from "./OversightNav";
import PageReveal from "./PageReveal";
import Sidebar from "./Sidebar";
import WorkspaceSwitcher from "./WorkspaceSwitcher";
import { TourProvider, useTour } from "./Tour";

const PUBLIC = ["/login", "/setup"];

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

// these pages work before there is a workspace
const WITHOUT_WORKSPACE = ["/connections", "/users", "/account"];

function NoWorkspace({ admin }: { admin: boolean }) {
  return (
    <Card className="mx-auto max-w-xl">
      <CardHeader><CardTitle className="font-display text-3xl font-extralight">{admin ? "Set up your first workspace" : "No workspace yet"}</CardTitle></CardHeader>
      <CardContent className="space-y-4 text-sm text-muted-foreground">
        {!admin ? <p>You have not been added to a workspace. Ask an admin to add you.</p> : (
          <>
            <p>A workspace is one Jira project and its repository. Nothing is set up yet.</p>
            <ol className="list-decimal space-y-1 pl-5">
              <li>Connect Jira, Confluence and GitHub.</li>
              <li>Create a workspace from a Jira project and choose its repository.</li>
              <li>Add the people who will test it.</li>
            </ol>
            <Link href="/connections"><Button>Open Setup</Button></Link>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { me, status } = useAuth();
  const [hasWorkspace, setHasWorkspace] = useState<boolean | null>(null);   // null = not known yet
  useEffect(() => { get("/api/workspaces").then((r) => setHasWorkspace(r.workspaces.length > 0)).catch(() => setHasWorkspace(true)); }, [path]);
  const [drawer, setDrawer] = useState(false);
  const [palette, setPalette] = useState(false);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((p) => !p); } };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-[100] focus:rounded focus:bg-card focus:p-2">Skip to content</a>
      <Sidebar open={drawer} onClose={() => setDrawer(false)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/80 px-4 backdrop-blur sm:px-6 lg:px-8">
          <Button variant="outline" size="icon" className="bg-card lg:hidden" aria-label="Open menu" onClick={() => setDrawer(true)}><Menu /></Button>
          <Button variant="outline" onClick={() => setPalette(true)} className="h-9 max-w-md min-w-0 flex-1 justify-start gap-2 overflow-hidden bg-card px-3 font-normal text-muted-foreground hover:border-ember/60">
            <Search aria-hidden /><span className="flex-1 truncate text-left">Search or jump to…</span>
            <kbd className="hidden rounded border bg-muted px-1.5 py-0.5 font-mono text-[10px] sm:block">Ctrl K</kbd>
          </Button>
          <div className="hidden flex-1 sm:block" />
          <WorkspaceSwitcher />
          <UserMenu />
        </header>
        <main id="main" className="mx-auto w-full max-w-[1400px] min-w-0 flex-1 px-4 py-6 sm:px-6 sm:py-9 lg:px-8">
          <OversightNav />
          <PageReveal key={path}>
            {hasWorkspace || WITHOUT_WORKSPACE.includes(path) ? children
              : hasWorkspace === null ? <Skeleton className="h-40 w-full" />
              : <NoWorkspace admin={!status?.auth_enabled || me?.role === "admin"} />}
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
