const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? (typeof window === "undefined"
  ? "http://localhost:8000"
  : window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
    ? "http://localhost:8000"
    : "/api");

export async function apiRequest(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (init.method && !["GET", "HEAD", "OPTIONS"].includes(init.method.toUpperCase())) {
    const csrfResponse = await fetch(`${API_BASE}/auth/csrf`, { credentials: "include", cache: "no-store" });
    if (!csrfResponse.ok) throw new Error("Unable to start a secure request. Please reload and try again.");
    const csrf = (await csrfResponse.json()) as { csrf_token: string };
    headers.set("X-CSRF-Token", csrf.csrf_token);
  }
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "include", cache: "no-store" });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The request could not be completed.");
  return data;
}

export type User = { id: number; email: string; role: "manager" | "trader"; created_at: string };
