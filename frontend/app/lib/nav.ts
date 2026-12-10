import {
  BookOpenText, Bug, Cable, FileText, Gauge, LayoutDashboard, ListChecks, Lock, MessagesSquare, Rocket, Scale, Settings2, ShieldCheck, TrafficCone, Users,
  type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; hint: string; badge?: boolean; adminOnly?: boolean; tour?: string };
export type NavGroup = { id: string; label: string; items: NavItem[] };

/** Work first, then the things that make the work trustworthy: gate, safety, security, evals, governance, reports. */
export const NAV_GROUPS: NavGroup[] = [
  { id: "work", label: "Work", items: [
    { href: "/", label: "Dashboard", icon: LayoutDashboard, hint: "What needs you, and how quality looks", tour: "nav-dashboard" },
    { href: "/stories", label: "Stories", icon: BookOpenText, hint: "Jira stories and generated test cases", tour: "nav-stories" },
    { href: "/review", label: "Review queue", icon: ListChecks, badge: true, hint: "Approvals waiting for a person", tour: "nav-review" },
    { href: "/triage", label: "Triage board", icon: Bug, hint: "Failed tests, classified and fixed", tour: "nav-triage" },
    { href: "/ask", label: "Ask-QA", icon: MessagesSquare, hint: "Ask questions about your project" },
  ] },
  { id: "trust", label: "Trust", items: [
    { href: "/release-gate", label: "Release gate", icon: TrafficCone, hint: "Score and impact of a change before production", tour: "nav-gate" },
    { href: "/safety", label: "Safety", icon: ShieldCheck, hint: "Guardrails, red-teaming, content safety" },
    { href: "/security", label: "Security", icon: Lock, hint: "Sign-in, roles, data handling, audit log" },
    { href: "/evals", label: "Evals", icon: Gauge, hint: "Quality of the AI, measured on real models" },
    { href: "/governance", label: "Governance", icon: Scale, hint: "Readiness, approved changes, audit integrity" },
    { href: "/reports", label: "Reports", icon: FileText, hint: "Evidence to email or archive" },
  ] },
  { id: "operate", label: "Operate", items: [
    { href: "/onboarding", label: "App onboarding", icon: Rocket, hint: "Teach QAForge about an application" },
    { href: "/connections", label: "Connections", icon: Cable, hint: "Jira, TestRail, GitHub and models", tour: "nav-connections" },
    { href: "/admin", label: "Operations", icon: Settings2, hint: "Agents, models, runs, knowledge" },
    { href: "/users", label: "Users", icon: Users, hint: "Accounts, roles and MFA", adminOnly: true },
  ] },
];

export const ALL_NAV: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);
