export type NavItem = { href: string; label: string; icon: string; hint: string; badge?: boolean; adminOnly?: boolean; tour?: string };
export type NavGroup = { id: string; label: string; items: NavItem[] };

/** The journey, not an alphabet: set up, plan, test and triage, release, administer. */
export const NAV_GROUPS: NavGroup[] = [
  { id: "start", label: "Start", items: [
    { href: "/", label: "Dashboard", icon: "◧", hint: "What needs you, and how quality looks", tour: "nav-dashboard" },
    // { href: "/test-drive", label: "Test drive", icon: "▶", hint: "Try the whole flow on sample data" },
  ] },
  { id: "plan", label: "Plan", items: [
    { href: "/stories", label: "Stories", icon: "▤", hint: "Jira stories and generated test cases", tour: "nav-stories" },
    { href: "/ask", label: "Ask-QA", icon: "?", hint: "Ask questions about your project" },
    // { href: "/onboarding", label: "App onboarding", icon: "⚐", hint: "Teach QAForge about an application" },
  ] },
  { id: "run", label: "Test & triage", items: [
    { href: "/review", label: "Review queue", icon: "✓", badge: true, hint: "Approvals waiting for a person", tour: "nav-review" },
    { href: "/triage", label: "Triage board", icon: "⚑", hint: "Failed tests, classified and fixed", tour: "nav-triage" },
    // { href: "/ai-testing", label: "AI app testing", icon: "◈", hint: "Test an AI feature for safety and quality" },
  ] },
  { id: "release", label: "Release", items: [
    { href: "/release-gate", label: "Release gate", icon: "🚦", hint: "Score and impact of a change before production", tour: "nav-gate" },
  ] },
  { id: "admin", label: "Admin", items: [
    { href: "/connections", label: "Connections", icon: "⚡", hint: "Jira, TestRail, GitHub and models", tour: "nav-connections" },
    { href: "/admin", label: "Admin & observability", icon: "⚙", hint: "Governance, guardrails, traces, audit" },
    { href: "/users", label: "Users", icon: "☺", hint: "Accounts, roles and MFA", adminOnly: true },
  ] },
];

export const ALL_NAV: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);
