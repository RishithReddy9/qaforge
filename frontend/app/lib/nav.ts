import {
  BookOpenText, Bug, Cable, ChartColumn, Wrench, FileText, FlaskConical, Gauge, LayoutDashboard, ListChecks, MessagesSquare, Scale, Settings2, ShieldCheck, TrafficCone, Users,
  type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; hint: string; badge?: boolean; adminOnly?: boolean; demoToo?: boolean; leadToo?: boolean; tour?: string };

/** Admin-only entries are hidden from others; `demoToo` ones still show when sign-in is off (nothing is enforced then),
 *  and `leadToo` ones also show to leads. */
export function navVisible(n: NavItem, me: { auth_enabled: boolean; permissions?: { manage_users: boolean; onboarding_approvers: boolean } } | null): boolean {
  return !n.adminOnly || !!me?.permissions?.manage_users || (!!n.demoToo && !!me && !me.auth_enabled) || (!!n.leadToo && !!me?.permissions?.onboarding_approvers);
}
export type NavGroup = { id: string; label: string; items: NavItem[] };

/** Work first, then the things that make the work trustworthy: gate, metrics, safety, evals, governance, reports. */
export const NAV_GROUPS: NavGroup[] = [
  { id: "work", label: "Work", items: [
    { href: "/", label: "Dashboard", icon: LayoutDashboard, hint: "What needs you, and how quality looks", tour: "nav-dashboard" },
    { href: "/stories", label: "Stories", icon: BookOpenText, hint: "Jira stories and generated test cases", tour: "nav-stories" },
    { href: "/tests", label: "Test cases", icon: FlaskConical, hint: "The test library and pass / fail results" },
    { href: "/review", label: "Review queue", icon: ListChecks, badge: true, hint: "Approvals waiting for a person", tour: "nav-review" },
    { href: "/triage", label: "Triage board", icon: Bug, hint: "Failed tests, classified and fixed", tour: "nav-triage" },
    { href: "/ask", label: "Ask-QA", icon: MessagesSquare, hint: "Ask questions about your project" },
  ] },
  { id: "trust", label: "Trust", items: [
    { href: "/release-gate", label: "Release gate", icon: TrafficCone, hint: "Score and impact of a change before production", tour: "nav-gate" },
    { href: "/metrics", label: "Metrics", icon: ChartColumn, hint: "Cost, guardrails, evals and Azure services" },
    { href: "/safety", label: "Safety", icon: ShieldCheck, hint: "Guardrails, red-teaming, content safety" },
    { href: "/evals", label: "Evals", icon: Gauge, hint: "Quality of the AI, measured on real models" },
    { href: "/governance", label: "Governance & security", icon: Scale, hint: "Release readiness, change control, access and the audit trail" },
    { href: "/reports", label: "Reports", icon: FileText, hint: "Evidence to email or archive" },
  ] },
  { id: "operate", label: "Operate", items: [
    { href: "/connections", label: "Setup", icon: Cable, hint: "Connect systems, create workspaces, assign members, describe applications", adminOnly: true, demoToo: true, leadToo: true, tour: "nav-connections" },
    { href: "/admin", label: "Operations", icon: Settings2, hint: "Agents, models, runs, knowledge" },
    { href: "/developer-tools", label: "Developer tools", icon: Wrench, hint: "Download every report as a file" },
    { href: "/users", label: "Users", icon: Users, hint: "Accounts, roles and MFA", adminOnly: true },
  ] },
];

export const ALL_NAV: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);
