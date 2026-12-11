import {
  BookOpenText, Bug, Cable, ClipboardCheck, FileText, FlaskConical, Inbox, MessagesSquare, ShieldCheck, Users,
  type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; hint: string; badge?: boolean; adminOnly?: boolean; demoToo?: boolean; also?: string[]; tour?: string };
export type NavGroup = { id: string; label: string; items: NavItem[] };

/** Admin-only entries are hidden from others; `demoToo` ones still show when sign-in is off (nothing is enforced then). */
export function navVisible(n: NavItem, me: { auth_enabled: boolean; permissions?: { manage_users: boolean } } | null): boolean {
  return !n.adminOnly || !!me?.permissions?.manage_users || (!!n.demoToo && !!me && !me.auth_enabled);
}

/** The pages that make up the admin's "AI oversight" area, in the order of its tabs. */
export const OVERSIGHT = [
  { href: "/governance", label: "Governance & security" },
  { href: "/safety", label: "Safety" },
  { href: "/evals", label: "Evals" },
  { href: "/metrics", label: "Metrics" },
  { href: "/admin", label: "Operations" },
  { href: "/oversight", label: "Reports" },
];

export const NAV_GROUPS: NavGroup[] = [
  { id: "work", label: "Work", items: [
    { href: "/", label: "My work", icon: Inbox, badge: true, hint: "What is waiting for you", tour: "nav-mywork" },
    { href: "/stories", label: "Stories", icon: BookOpenText, hint: "Jira stories and their test cases", tour: "nav-stories" },
    { href: "/tests", label: "Test cases", icon: FlaskConical, hint: "The test library and pass / fail results" },
    { href: "/triage", label: "Failures", icon: Bug, hint: "Failed tests: why they failed and what was done", tour: "nav-triage" },
    { href: "/release-gate", label: "Test evidence", icon: ClipboardCheck, hint: "What has been tested for a change", tour: "nav-gate" },
    { href: "/ask", label: "Ask", icon: MessagesSquare, hint: "Ask questions about your project" },
    { href: "/reports", label: "Reports", icon: FileText, hint: "Coverage, traceability, failures and sign-off" },
  ] },
  { id: "admin", label: "Admin", items: [
    { href: "/governance", label: "AI oversight", icon: ShieldCheck, hint: "Safety, evals, governance, metrics and operations", adminOnly: true, demoToo: true, also: OVERSIGHT.map((o) => o.href) },
    { href: "/connections", label: "Setup", icon: Cable, hint: "Connect systems, create workspaces, assign members", adminOnly: true, demoToo: true, tour: "nav-connections" },
    { href: "/users", label: "Users", icon: Users, hint: "Accounts, roles and MFA", adminOnly: true },
  ] },
];

export const ALL_NAV: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);

export function navActive(n: NavItem, path: string): boolean {
  return n.href === "/" ? path === "/" : [n.href, ...(n.also || [])].some((h) => path.startsWith(h));
}
