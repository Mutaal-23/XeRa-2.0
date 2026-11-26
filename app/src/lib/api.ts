const BASE = "/api/v1";

export interface Capabilities {
  runtime: string;
  runtime_configured: boolean;
  llm_configured: boolean;
  llm_model: string | null;
  llm_key_present: boolean;
  brain_ready?: boolean;
  voice: string;
  voice_model?: string | null;
  lens_shared?: boolean;
  asr?: string;
  asr_model?: string | null;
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

export interface AgentInfo {
  name: string;
  relation: string;
  role: string;
  privacy_scope: string;
  lane: string;
  model: string;
}

export interface Fact {
  attribute: string;
  value: string;
  source: string;
  confidence: number;
}

export interface JournalEntry {
  id: number;
  agent_id: string;
  entry: string;
  created_at: string;
}

export interface ToolInfo {
  name: string;
  description: string;
  permissions: string[];
  requires_approval: boolean;
  reversible: boolean;
}

export interface Approval {
  id: number;
  tool: string;
  subject: string;
  status: string;
  requested_at: string;
  expires_at: string | null;
}

export interface AvatarInfo {
  agent: string;
  outfit: string;
  label: string;
  url: string;
  night: boolean;
}

const JSON_HEADERS = { "Content-Type": "application/json" };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { headers: JSON_HEADERS, ...init });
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

export interface ChatSummary {
  session_id: string;
  title: string;
  messages: number;
  last_at: string;
}

export interface StoredMessage {
  id: number;
  agent: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
}

export function listSessions(): Promise<{ sessions: ChatSummary[] }> {
  return request<{ sessions: ChatSummary[] }>(`${BASE}/sessions`);
}

export function getHistory(
  sessionId: string,
): Promise<{ session_id: string; messages: StoredMessage[] }> {
  return request<{ session_id: string; messages: StoredMessage[] }>(
    `${BASE}/sessions/${sessionId}/history`,
  );
}

export async function closeSession(sessionId: string): Promise<void> {
  await fetch(`${BASE}/sessions/${sessionId}`, { method: "DELETE" });
}

export interface TurnOptions {
  agent?: string;
  mode?: "normal" | "work" | "gentle";
  route?: "auto" | "voice" | "brain";
  reasoning_effort?: "low" | "high";
}

/**
 * Send a turn. The streamed body is drained; the answer arrives on the
 * session's event stream, which the UI already listens to.
 */
export async function sendTurn(
  sessionId: string,
  text: string,
  options: TurnOptions = {},
): Promise<void> {
  const response = await fetch(`${BASE}/turns`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ session_id: sessionId, text, ...options }),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => response.statusText);
    throw new Error(`${response.status}: ${detail.slice(0, 140)}`);
  }
  await response.text();
}

export function getAgents(): Promise<{ agents: AgentInfo[] }> {
  return request<{ agents: AgentInfo[] }>(`${BASE}/agents`);
}

export function getMemoryProfile(): Promise<{ facts: Fact[] }> {
  return request<{ facts: Fact[] }>(`${BASE}/memory/profile`);
}

export function getJournal(limit = 20): Promise<{ entries: JournalEntry[] }> {
  return request<{ entries: JournalEntry[] }>(`${BASE}/memory/journal?limit=${limit}`);
}

export function getTools(): Promise<{ tools: ToolInfo[] }> {
  return request<{ tools: ToolInfo[] }>(`${BASE}/tools`);
}

export function getApprovals(): Promise<{ approvals: Approval[] }> {
  return request<{ approvals: Approval[] }>(`${BASE}/approvals`);
}

export function getAvatar(agent = "hera"): Promise<AvatarInfo> {
  return request<AvatarInfo>(`${BASE}/avatar?agent=${encodeURIComponent(agent)}`);
}

export function resolveApproval(
  id: number,
  decision: "approve" | "deny",
): Promise<{ status: string }> {
  return request<{ status: string }>(`${BASE}/approvals/${id}/resolve`, {
    method: "POST",
    body: JSON.stringify({ decision }),
  });
}

export async function synthesizeSpeech(text: string): Promise<Blob> {
  const response = await fetch(`${BASE}/speech/synthesize`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ text }),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => response.statusText);
    throw new Error(`${response.status}: ${detail.slice(0, 140)}`);
  }
  return response.blob();
}

export interface SpeechStatus {
  asr: "ready" | "unavailable";
  model: string;
  recording: boolean;
  tts: "ready" | "unavailable";
}

export function reactToPoke(region: string, agent = "hera"): Promise<{ text: string }> {
  return request<{ text: string }>(`${BASE}/reactions`, {
    method: "POST",
    body: JSON.stringify({ region, agent }),
  });
}

export function getSpeechStatus(): Promise<SpeechStatus> {
  return request<SpeechStatus>(`${BASE}/speech/status`);
}

export function startListening(): Promise<{ recording: boolean }> {
  return request<{ recording: boolean }>(`${BASE}/speech/listen/start`, { method: "POST" });
}

export function stopListening(): Promise<{ text: string }> {
  return request<{ text: string }>(`${BASE}/speech/listen/stop`, { method: "POST" });
}

export function cancelListening(): Promise<{ recording: boolean }> {
  return request<{ recording: boolean }>(`${BASE}/speech/listen/cancel`, { method: "POST" });
}
