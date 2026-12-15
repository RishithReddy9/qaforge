import {
  BookOpenText, Bug, Cable, FileText, FlaskConical, ListChecks, MessagesSquare, ShieldCheck, TrafficCone, Users,
  type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; hint: string; badge?: boolean; adminOnly?: boolean; demoToo?: boolean; leadToo?: boolean; tour?: string };

/** Admin-only entries are hidden from others; `demoToo` ones still show when sign-in is off (nothing is enforced then),
 *  and `leadToo` ones also show to leads. */
export function navVisible(n: NavItem, me: { auth_enabled: boolean; permissions?: { manage_users: boolean; onboarding_approvers: boolean } } | null): boolean {
  return !n.adminOnly || !!me?.permissions?.manage_users || (!!n.demoToo && !!me && !me.auth_enabled) || (!!n.leadToo && !!me?.permissions?.onboarding_approvers);
}
export type NavGroup = { id: string; label: string; items: NavItem[] };

/** The tester's daily menu, then the admin pages. */
export const NAV_GROUPS: NavGroup[] = [
  { id: "work", label: "Work", items: [
    { href: "/", label: "My work", icon: ListChecks, badge: true, hint: "What is waiting for you", tour: "nav-dashboard" },
    { href: "/stories", label: "Stories", icon: BookOpenText, hint: "Jira stories and their test cases", tour: "nav-stories" },
    { href: "/tests", label: "Test cases", icon: FlaskConical, hint: "The test library and pass / fail results" },
    { href: "/triage", label: "Failures", icon: Bug, hint: "Failed tests, sorted by cause", tour: "nav-triage" },
    { href: "/release-gate", label: "Impact analyzer", icon: TrafficCone, hint: "Impact analysis and what has been tested for a change or a release", tour: "nav-gate" },
    { href: "/ask", label: "Ask", icon: MessagesSquare, hint: "Ask questions about your project" },
    { href: "/reports", label: "Reports", icon: FileText, hint: "Coverage, traceability, failures and sign-off" },
  ] },
  { id: "admin", label: "Admin", items: [
    { href: "/oversight", label: "AI oversight", icon: ShieldCheck, hint: "Safety, evals, governance, metrics and operations", adminOnly: true, demoToo: true, leadToo: true },
    { href: "/connections", label: "Setup", icon: Cable, hint: "Connect systems, create workspaces, assign members, describe applications", adminOnly: true, demoToo: true, leadToo: true, tour: "nav-connections" },
    { href: "/users", label: "Users", icon: Users, hint: "Accounts, roles and MFA", adminOnly: true },
  ] },
];

export const ALL_NAV: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);
