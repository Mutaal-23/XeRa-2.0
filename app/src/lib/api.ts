const BASE = "/api/v1";

export interface Capabilities {
  runtime: string;
  runtime_configured: boolean;
  llm_configured: boolean;
  llm_model: string | null;
  llm_key_present: boolean;
  voice: string;
  avatar: string;
}

export interface Health {
  status: string;
  service: string;
  version: string;
  env: string;
  capabilities: Capabilities;
}

export interface SessionInfo {
  session_id: string;
  created_at: string;
  client: string;
  runtime: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => response.statusText);
    throw new Error(`${response.status}: ${detail.slice(0, 140)}`);
  }

  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) {
    throw new Error(
      "The API returned HTML instead of JSON. Is the backend running on :8787 and proxied?",
    );
  }
  return (await response.json()) as T;
}

export function getHealth(): Promise<Health> {
  return request<Health>("/health");
}

export function createSession(client = "web"): Promise<SessionInfo> {
  return request<SessionInfo>(`${BASE}/sessions`, {
    method: "POST",
    body: JSON.stringify({ client }),
  });
}

export async function closeSession(sessionId: string): Promise<void> {
  await fetch(`${BASE}/sessions/${sessionId}`, { method: "DELETE" });
}
