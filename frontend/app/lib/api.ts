export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(message: string, status: number, code = "") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

let signedInUser = "";
/** Set by the auth provider. With sign-in on, the server ignores any name we send; this is for display and the demo (sign-in off) mode. */
export function setCurrentUser(u: string) { signedInUser = u; }

const WORKSPACE_KEY = "qaforge.workspace";
/** The workspace picked in the header. Only a request: the server refuses it unless you are a member. */
export function getWorkspace(): string {
  if (typeof window === "undefined") return "";
  try { return window.localStorage.getItem(WORKSPACE_KEY) || ""; } catch { return ""; }
}
export function setWorkspace(key: string) {
  try { if (key) window.localStorage.setItem(WORKSPACE_KEY, key); else window.localStorage.removeItem(WORKSPACE_KEY); } catch { /* private mode */ }
}

function headers(json: boolean): Record<string, string> {
  const h: Record<string, string> = { "X-QAForge-CSRF": "1", "X-QAForge-User": currentUser() };
  const ws = getWorkspace();
  if (ws) h["X-QAForge-Workspace"] = ws;
  if (json) h["Content-Type"] = "application/json";
  return h;
}

const SILENT = ["/api/auth/login", "/api/auth/setup", "/api/auth/status", "/api/auth/mfa/verify", "/api/auth/mfa/enable"];

async function fail(r: Response, path: string): Promise<never> {
  const text = await r.text();
  let message = text, code = "";
  try {
    const j = JSON.parse(text);
    code = j.code || "";
    message = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d: any) => d.msg).join("; ") : text;
  } catch { /* not JSON */ }
  if (r.status === 401 && typeof window !== "undefined" && !SILENT.includes(path)) {
    window.dispatchEvent(new CustomEvent("qaforge:unauthorized", { detail: { code } }));
  }
  if (code === "workspace_forbidden" && typeof window !== "undefined" && getWorkspace()) {
    setWorkspace("");            // the remembered workspace is no longer ours
    window.location.reload();
  }
  throw new ApiError(message || `${r.status}`, r.status, code);
}

export async function get<T = any>(path: string): Promise<T> {
  const r = await fetch(`${API}${path}`, { cache: "no-store", credentials: "include", headers: headers(false) });
  if (!r.ok) await fail(r, path);
  return r.json();
}

export async function send<T = any>(path: string, body: unknown = {}, method = "POST"): Promise<T> {
  const r = await fetch(`${API}${path}`, { method, credentials: "include", headers: headers(true), body: JSON.stringify(body) });
  if (!r.ok) await fail(r, path);
  return r.json();
}

export const USER_KEY = "qaforge.user";
export function currentUser(): string {
  if (signedInUser) return signedInUser;
  if (typeof window === "undefined") return "tester";
  try {
    return window.localStorage.getItem(USER_KEY) || "tester";
  } catch {
    return "tester";
  }
}

export function fmtDate(s?: string | null): string {
  if (!s) return "—";
  const d = new Date(s.endsWith("Z") ? s : s + "Z");
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
