/**
 * Individual accounts: the session cookie and the calls under /auth.
 *
 * Signing in is the only way to use the API. The cookie is HttpOnly, so no script here can read it: every request is sent with `credentials: "include"` and the
 * browser attaches it. Requests that change something also carry the CSRF token, which comes from /auth/me and is
 * kept only in memory (never in localStorage). The server checks all of this again; hiding a button here is only a
 * convenience, never a permission.
 */
"use client";

import { useEffect, useState } from "react";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Role = "admin" | "faculty" | "student";
export interface Me {
  id: string;
  name: string;
  email: string;
  role: Role;
  roll_no: string | null;
}

export class AccountError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);
let me: Me | null | undefined; // undefined: not asked yet
let unreachable = false; // the last question who is signed in got no answer: not the same as nobody
let csrf = "";
let pending: Promise<Me | null> | null = null;
const listeners = new Set<() => void>();

function publish(next: Me | null, token = "", noAnswer = false) {
  me = next;
  csrf = token;
  unreachable = noAnswer;
  listeners.forEach((l) => l());
}

async function detailOf(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return "Please check the form: some fields are missing or too long.";
  } catch {
    /* not JSON */
  }
  return "";
}

/** fetch with the cookie, and the CSRF token on writes. Throws AccountError with the server's message. */
export async function accountFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  // A page can be used before it knows who is signed in. A change made that early would go without the token and be refused.
  if (!SAFE.has(method) && !csrf && pending) await pending;
  const headers = new Headers(init.headers);
  if (!SAFE.has(method) && csrf) headers.set("X-CSRF-Token", csrf);
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, method, headers, credentials: "include" });
  } catch {
    throw new AccountError(0, "Cannot reach the backend. Check the connection, then try again.");
  }
  if (res.status === 401 && me) publish(null); // the session ended (expired, logged out elsewhere, deactivated)
  return res;
}

async function json<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await accountFetch(path, init);
  if (!res.ok) {
    const detail = await detailOf(res);
    throw new AccountError(res.status, detail || `Request failed (${res.status}).`);
  }
  return (await res.json()) as T;
}

const body = (data: unknown, method = "POST"): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});

interface MeResponse {
  user: Me;
  csrf_token: string;
}

/** Versions before individual accounts kept a shared API key in localStorage under this name. It opens nothing now;
 * remove it so no key stays behind on a shared computer. */
const OLD_KEY_STORAGE = "snaptix.conn.v1";
function forgetOldKeys(): void {
  try {
    window.localStorage.removeItem(OLD_KEY_STORAGE);
  } catch {
    /* storage unavailable: nothing was stored */
  }
}

/** Who is signed in, asked once per page load (and again after sign-in or sign-out). */
export function loadMe(force = false): Promise<Me | null> {
  if (typeof window !== "undefined") forgetOldKeys();
  if (!force && me !== undefined) return Promise.resolve(me);
  if (!force && pending) return pending;
  pending = (async () => {
    try {
      const res = await fetch(`${API_URL}/auth/me`, { credentials: "include" });
      if (!res.ok) {
        publish(null, "", res.status !== 401);
        return null;
      }
      const data = (await res.json()) as MeResponse;
      publish(data.user, data.csrf_token);
      return data.user;
    } catch {
      publish(null, "", true);
      return null;
    } finally {
      pending = null;
    }
  })();
  return pending;
}

interface AccountState { me: Me | null; loading: boolean; /** The server did not say who is signed in. */ unreachable: boolean }

export function useAccount(): AccountState {
  const now = (): AccountState => ({ me: me ?? null, loading: me === undefined, unreachable });
  const [state, setState] = useState<AccountState>(now);
  useEffect(() => {
    const update = () => setState(now());
    listeners.add(update);
    loadMe().then(update);
    return () => {
      listeners.delete(update);
    };
  }, []);
  return state;
}

export function homeFor(role: Role): string {
  return role === "admin" ? "/admin" : role === "faculty" ? "/faculty/workflow" : "/student";
}

// ---------- account ----------
export async function login(email: string, password: string): Promise<Me> {
  const data = await json<MeResponse>("/auth/login", body({ email, password }));
  publish(data.user, data.csrf_token);
  return data.user;
}

/** Throws while the session may still be open: a page that said "signed out" would leave it to the next person at this computer. */
export async function logout(): Promise<void> {
  const end = () => accountFetch("/auth/logout", { method: "POST" });
  let res = await end();
  if (res.status === 403 && (await loadMe(true))) res = await end(); // another tab signed in since, with a new token
  if (!res.ok && res.status !== 401 && me) {
    throw new AccountError(res.status, (await detailOf(res)) || "The server could not end the session.");
  }
  publish(null);
}

export async function register(code: string, email: string, name: string, password: string): Promise<Me> {
  const data = await json<MeResponse>("/auth/register", body({ code, email, name, password }));
  publish(data.user, data.csrf_token);
  return data.user;
}

export async function resetPassword(code: string, newPassword: string): Promise<void> {
  await json("/auth/reset-password", body({ code, new_password: newPassword }));
  publish(null);
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  const data = await json<MeResponse>("/auth/password",
    body({ current_password: currentPassword, new_password: newPassword }));
  publish(data.user, data.csrf_token); // every session ended; this is the new one
}

// ---------- invitations and administration ----------
export interface Invite {
  id: string;
  role: "faculty" | "student";
  roll_no: string | null;
  email: string | null;
  state: string;
  expires_at: string;
  created_at: string;
  code?: string; // only in the answer to creating it, shown once
  delivery?: Delivery; // only in that answer: whether it was also emailed
}

/** emailed | failed | not_configured (no SMTP) | no_email (no address to send to). */
export type Delivery = "emailed" | "failed" | "not_configured" | "no_email";

export interface UserRow {
  id: string;
  name: string;
  email: string;
  role: Role;
  is_active: boolean;
  roll_no?: string | null;
  last_login_at?: string | null;
}

export interface AssessmentRow {
  id: string;
  title: string;
  status: string;
  subject: string;
  is_demo: boolean;
  my_role?: "owner" | "grader";
  can_publish?: boolean;
}

export interface Member {
  user_id: string;
  name: string;
  email: string;
  role: "owner" | "grader";
  can_publish: boolean;
  is_active: boolean;
}

export const accounts = {
  invites: () => json<Invite[]>("/auth/invites"),
  createInvite: (b: { role: "faculty" | "student"; email?: string; roll_no?: string; assessment_id?: string;
    expires_in_hours?: number }) => json<Invite>("/auth/invites", body(b)),
  revokeInvite: (id: string) => json(`/auth/invites/${encodeURIComponent(id)}/revoke`, { method: "POST" }),
  users: () => json<UserRow[]>("/auth/admin/users"),
  deactivate: (id: string) => json<UserRow>(`/auth/admin/users/${encodeURIComponent(id)}/deactivate`, { method: "POST" }),
  activate: (id: string) => json<UserRow>(`/auth/admin/users/${encodeURIComponent(id)}/activate`, { method: "POST" }),
  resetCode: (id: string) => json<{ code: string; expires_at: string; delivery?: Delivery }>(
    `/auth/admin/users/${encodeURIComponent(id)}/reset-code`, { method: "POST" }),
  assessments: () => json<AssessmentRow[]>("/assessments"),
  members: (assessmentId: string) => json<Member[]>(`/assessments/${encodeURIComponent(assessmentId)}/members`),
  setMember: (assessmentId: string, b: { email: string; role: "owner" | "grader"; can_publish?: boolean }) =>
    json<Member>(`/assessments/${encodeURIComponent(assessmentId)}/members`, body(b)),
  removeMember: (assessmentId: string, userId: string) =>
    json(`/assessments/${encodeURIComponent(assessmentId)}/members/${encodeURIComponent(userId)}`, { method: "DELETE" }),
};

/** A link that opens the sign-up or reset page with the code filled in. The code is after #, which the browser never
 * sends to any server or in a Referer header; the page removes it from the address bar at once. */
export function codeLink(page: "register" | "reset-password", code: string): string {
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  return `${origin}/${page}#code=${encodeURIComponent(code)}`;
}

/** Read a code from #code=..., then remove it from the address bar and history entry. */
export function takeCodeFromUrl(): string {
  if (typeof window === "undefined") return "";
  const match = /(?:^#|&)code=([^&]+)/.exec(window.location.hash);
  if (!match) return "";
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return "";
  }
}
