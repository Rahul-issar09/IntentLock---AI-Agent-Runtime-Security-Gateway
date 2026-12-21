export type SessionInfo = { user_id: string; membership_id: string; tenant_id: string; tenant: string; login: string; roles: string[]; permissions: string[]; csrf_token: string };
export type Case = { id: string; reference: string; title: string; public_description: string; status: "open" | "closed"; priority: "low" | "normal" | "high" | "urgent"; version: number };
export type CasePage = { items: Case[]; next_cursor: string | null };
export type Summary = { total: number; open: number; closed: number; priorities: Record<string, number>; recent: Case[] };
export class ApiError extends Error { status: number; retryAfter: string | null; constructor(status: number, retryAfter: string | null = null) { super("Request failed"); this.status = status; this.retryAfter = retryAfter; } }
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try { response = await fetch(`/api/v1${path}`, { ...init, credentials: "same-origin", cache: "no-store", signal: init?.signal ?? AbortSignal.timeout(10000) }); }
  catch { throw new ApiError(0); }
  if (!response.ok) {
    if (response.status === 401 && path !== "/session" && typeof window !== "undefined") window.dispatchEvent(new Event("intentlock:session-expired"));
    throw new ApiError(response.status, response.headers.get("Retry-After"));
  }
  return response.json() as Promise<T>;
}
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 401) return "Your session has expired. Please sign in again.";
  if (error instanceof ApiError && error.status === 403) return "You do not have access to this information.";
  return "The service is unavailable. Check the backend connection and try again.";
}
