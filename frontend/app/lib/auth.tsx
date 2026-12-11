"use client";
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { get, send, setCurrentUser } from "./api";

export type Me = {
  auth_enabled: boolean; stage: "active" | "mfa_required" | "mfa_enroll"; username: string; display_name: string; email?: string;
  role: "tester" | "lead" | "admin"; role_source?: string; mfa_enabled: boolean; mfa_required: boolean; must_change_password: boolean;
  permissions: { gates: Record<string, boolean>; admin_actions: boolean; governance_approvers: boolean; onboarding_approvers: boolean; release_approvers: boolean; assigners: boolean; manage_users: boolean };
  session?: { id: string; expires_at: string; amr: string };
};
export type AuthStatus = { auth_enabled: boolean; needs_setup: boolean; setup_requires_token: boolean; password_min_length: number; sso_proxy: boolean };

type Ctx = {
  ready: boolean; status: AuthStatus | null; me: Me | null; refresh: () => Promise<Me | null>; logout: () => Promise<void>;
  can: (gate: string) => boolean;
};
const AuthCtx = createContext<Ctx>({ ready: false, status: null, me: null, refresh: async () => null, logout: async () => {}, can: () => true });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [me, setMe] = useState<Me | null>(null);

  const refresh = useCallback(async () => {
    let st: AuthStatus | null = null;
    try { st = await get<AuthStatus>("/api/auth/status"); setStatus(st); } catch { /* API offline: pages show their own error */ }
    let m: Me | null = null;
    try { m = await get<Me>("/api/auth/me"); } catch { m = null; }
    setMe(m);
    setCurrentUser(m && m.stage === "active" ? m.username : "");
    setReady(true);
    return m;
  }, []);

  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => {
    const onUnauthorized = () => { setMe(null); setCurrentUser(""); };
    window.addEventListener("qaforge:unauthorized", onUnauthorized);
    return () => window.removeEventListener("qaforge:unauthorized", onUnauthorized);
  }, []);

  const logout = useCallback(async () => {
    try { await send("/api/auth/logout"); } catch { /* already signed out */ }
    setMe(null); setCurrentUser("");
  }, []);

  const value = useMemo<Ctx>(() => ({
    ready, status, me, refresh, logout,
    can: (gate) => !me || !me.auth_enabled && !me.permissions ? true : me.permissions.gates[gate] !== false,
  }), [ready, status, me, refresh, logout]);
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>;
}

export const useAuth = () => useContext(AuthCtx);

/** Whether to offer a role-limited control. With sign-in off nothing is enforced, so everything is offered; the API decides. */
export function useMay(permission: "admin_actions" | "onboarding_approvers" | "release_approvers" | "assigners") {
  const { me } = useAuth();
  return !!me && (!me.auth_enabled || !!me.permissions?.[permission]);
}
