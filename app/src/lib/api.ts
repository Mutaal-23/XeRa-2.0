import type { HeraEvent } from "./events";

const BASE = "/api/v1";

export interface Capabilities {
  runtime: string;
  runtime_configured: boolean;
  llm_configured: boolean;
  llm_model: string | null;
  brain_fallback_model?: string | null;
  llm_key_present: boolean;
  brain_ready?: boolean;
  voice: string;
  voice_model?: string | null;
  lens_shared?: boolean;
  asr?: string;
  asr_model?: string | null;
  avatar: string;
  upstream_configured?: boolean;
  upstream_url?: string | null;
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
  id: number;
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
  session_id?: string | null;
  agent?: string | null;
}

export interface AvatarInfo {
  agent: string;
  outfit: string;
  label: string;
  url: string;
  night: boolean;
}

const JSON_HEADERS = { "Content-Type": "application/json" };

/** A failed HTTP response, carrying the status so callers can tell 401 apart. */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const unauthorizedHandlers = new Set<() => void>();

/**
 * Subscribe to authenticated requests the service answered with 401.
 *
 * This is how an expired web session finds its way back to the login screen:
 * the cookie is HttpOnly, so the UI can only learn about it from a response.
 */
export function onUnauthorized(handler: () => void): () => void {
  unauthorizedHandlers.add(handler);
  return () => {
    unauthorizedHandlers.delete(handler);
  };
}

function notifyUnauthorized(): void {
  for (const handler of unauthorizedHandlers) {
    try {
      handler();
    } catch {
      // A listener must never break the request that triggered it.
    }
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { headers: JSON_HEADERS, ...init });
  if (!response.ok) {
    if (response.status === 401) notifyUnauthorized();
    const detail = await response.text().catch(() => response.statusText);
    throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 140)}`);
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

export interface AuthStatus {
  required: boolean;
  authenticated: boolean;
}

/** Public probe: whether this service needs a token and whether we have one. */
export function getAuthStatus(): Promise<AuthStatus> {
  return request<AuthStatus>(`${BASE}/auth/status`);
}

/**
 * Exchange an access token for the service's HttpOnly session cookie.
 *
 * The token is only ever in this request body; it is never stored in
 * localStorage, sessionStorage or a log.
 */
export async function login(token: string): Promise<void> {
  const response = await fetch(`${BASE}/auth/login`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ token }),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => response.statusText);
    throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 140)}`);
  }
  // Consume an optional body without assuming the service sends one.
  await response.text().catch(() => "");
}

/** Ask the service to clear the web session cookie. */
export async function logout(): Promise<void> {
  const response = await fetch(`${BASE}/auth/logout`, { method: "POST" });
  if (!response.ok) {
    const detail = await response.text().catch(() => response.statusText);
    throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 140)}`);
  }
  await response.text().catch(() => "");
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
  media_id?: string | null;
  media_type?: string | null;
  media_alt?: string | null;
}

export function listSessions(): Promise<{ sessions: ChatSummary[] }> {
  return request<{ sessions: ChatSummary[] }>(`${BASE}/sessions`);
}

export function getLastSession(client = "web"): Promise<{ session_id: string | null }> {
  return request(`${BASE}/sessions/last/${encodeURIComponent(client)}`);
}

export function getHistory(
  sessionId: string,
  client = "web",
): Promise<{ session_id: string; messages: StoredMessage[] }> {
  return request<{ session_id: string; messages: StoredMessage[] }>(
    `${BASE}/sessions/${encodeURIComponent(sessionId)}/history?client=${encodeURIComponent(client)}`,
  );
}

export async function closeSession(sessionId: string): Promise<void> {
  const response = await fetch(`${BASE}/sessions/${sessionId}`, { method: "DELETE" });
  if (response.status === 401) notifyUnauthorized();
}

/**
 * Delete one conversation's stored messages.
 *
 * `DELETE /sessions/{id}` only closes a live session; the transcript lives in
 * memory, so deleting a chat means forgetting it there. Durable facts and
 * documents are intentionally kept by the service.
 */
export async function forgetChat(sessionId: string): Promise<void> {
  const response = await fetch(`${BASE}/memory/chats/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
  if (response.status === 401) notifyUnauthorized();
  // A 404 means there was nothing stored (an empty chat); that is success
  // from the caller's point of view.
}

export interface TurnOptions {
  agent?: string;
  mode?: "normal" | "work" | "gentle";
  route?: "auto" | "voice" | "brain";
  reasoning_effort?: "low" | "high";
}

/**
 * Send a turn and hand every event in its own stream to ``onEvent``.
 *
 * The session timeline is a second, independent subscription; if it is not
 * connected yet (first message after launch) its events are simply lost. The
 * turn's own stream always carries the same events, so feeding both into the
 * same reducer makes the answer independent of connection timing.
 */
export async function sendTurn(
  sessionId: string,
  text: string,
  options: TurnOptions = {},
  onEvent?: (event: HeraEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${BASE}/turns`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ session_id: sessionId, text, ...options }),
    signal,
  });
  if (!response.ok) {
    if (response.status === 401) notifyUnauthorized();
    const detail = await response.text().catch(() => response.statusText);
    throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 140)}`);
  }

  if (!onEvent || !response.body) {
    await response.text();
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let split = buffer.indexOf("\n\n");
    while (split !== -1) {
      const frame = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);
      for (const line of frame.split("\n")) {
        if (!line.startsWith("data:")) continue;
        try {
          onEvent(JSON.parse(line.slice(5).trim()) as HeraEvent);
        } catch {
          // A malformed frame is dropped, never fatal.
        }
      }
      split = buffer.indexOf("\n\n");
    }
  }
}

export function cancelTurn(turnId: string): Promise<{ turn_id: string; cancelled: boolean }> {
  return request(`${BASE}/turns/${encodeURIComponent(turnId)}/cancel`, { method: "POST" });
}

export function getAgents(): Promise<{ agents: AgentInfo[] }> {
  return request<{ agents: AgentInfo[] }>(`${BASE}/agents`);
}

export function getMemoryProfile(): Promise<{ facts: Fact[] }> {
  return request<{ facts: Fact[] }>(`${BASE}/memory/profile`);
}

export function correctFact(id: number, value: string): Promise<{ id: number; value: string }> {
  return request<{ id: number; value: string }>(`${BASE}/memory/facts/${id}/correct`, {
    method: "POST",
    body: JSON.stringify({ value }),
  });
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

export async function resumeApproval(
  id: number,
  onEvent: (event: HeraEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${BASE}/approvals/${id}/resume`, { method: "POST", signal });
  if (!response.ok || !response.body) {
    if (response.status === 401) notifyUnauthorized();
    const detail = await response.text().catch(() => response.statusText);
    throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 140)}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let split = buffer.indexOf("\n\n");
    while (split !== -1) {
      const frame = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);
      for (const line of frame.split("\n")) {
        if (!line.startsWith("data:")) continue;
        try {
          onEvent(JSON.parse(line.slice(5).trim()) as HeraEvent);
        } catch {
          // Ignore malformed frames.
        }
      }
      split = buffer.indexOf("\n\n");
    }
  }
}

export interface VoiceOption {
  id: string;
  name: string;
  agent: string;
  available: boolean;
}

export function getVoices(): Promise<{ voices: VoiceOption[] }> {
  return request<{ voices: VoiceOption[] }>(`${BASE}/speech/voices`);
}

export async function synthesizeSpeech(text: string, voice?: string, signal?: AbortSignal): Promise<Blob> {
  const response = await fetch(`${BASE}/speech/synthesize`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ text, ...(voice ? { voice } : {}) }),
    signal,
  });
  if (!response.ok) {
    if (response.status === 401) notifyUnauthorized();
    const detail = await response.text().catch(() => response.statusText);
    throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 140)}`);
  }
  return response.blob();
}

export interface SpeechStatus {
  asr: "ready" | "unavailable";
  model: string;
  recording: boolean;
  tts: "ready" | "unavailable";
}

export function reactToPoke(region: string, agent = "hera", sessionId?: string | null): Promise<{ text: string }> {
  return request<{ text: string }>(`${BASE}/reactions`, {
    method: "POST",
    body: JSON.stringify({ region, agent, ...(sessionId ? { session_id: sessionId } : {}) }),
  });
}

export function reportBehaviorFact(
  sessionId: string,
  fact: "listening" | "not_listening" | "transcribing" | "speech_started" | "speech_ended" | "speech_interrupted",
  agent = "hera",
): Promise<{ state: string; emotion: string; agent: string }> {
  return request(`${BASE}/sessions/${sessionId}/behavior`, {
    method: "POST",
    body: JSON.stringify({ fact, agent }),
  });
}

export interface DocumentInfo {
  id: string;
  filename: string;
  agent: string;
  chunks: number;
  characters: number;
}

export async function uploadDocument(file: File, agent = "hera"): Promise<DocumentInfo> {
  const response = await fetch(`${BASE}/documents`, {
    method: "POST",
    headers: { "X-Filename": file.name, "X-Agent": agent },
    body: file,
  });
  if (!response.ok) {
    if (response.status === 401) notifyUnauthorized();
    const detail = await response.text().catch(() => response.statusText);
    throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 140)}`);
  }
  return (await response.json()) as DocumentInfo;
}

export interface WorkspacePreset {
  id: string;
  name: string;
  cwd: string;
  cwd_available: boolean;
  open_cwd: boolean;
  apps: Array<{ name: string; desktop_id: string }>;
}

export function getWorkspaces(): Promise<{ workspaces: WorkspacePreset[] }> {
  return request(`${BASE}/workspaces`);
}

export function launchWorkspace(id: string): Promise<{ id: string; name: string; launched: string[] }> {
  return request(`${BASE}/workspaces/${encodeURIComponent(id)}/launch`, { method: "POST" });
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

export function transcribeSpeech(blob: Blob, filename = "clip.webm"): Promise<{ text: string }> {
  return fetch(`${BASE}/speech/transcribe`, {
    method: "POST",
    headers: { "Content-Type": blob.type || "application/octet-stream", "X-Filename": filename },
    body: blob,
  }).then(async (response) => {
    if (!response.ok) {
      if (response.status === 401) notifyUnauthorized();
      const detail = await response.text().catch(() => response.statusText);
      throw new ApiError(response.status, `${response.status}: ${detail.slice(0, 140)}`);
    }
    return (await response.json()) as { text: string };
  });
}

export function startLive(): Promise<{ live: boolean }> {
  return request<{ live: boolean }>(`${BASE}/speech/live/start`, { method: "POST" });
}

export function stopLive(): Promise<{ live: boolean }> {
  return request<{ live: boolean }>(`${BASE}/speech/live/stop`, { method: "POST" });
}

export const liveMuteUrl = `${BASE}/speech/live/mute`;

export function muteLive(muted: boolean): Promise<{ muted: boolean }> {
  return request<{ muted: boolean }>(liveMuteUrl, {
    method: "POST",
    body: JSON.stringify({ muted }),
  });
}

export const liveEventsUrl = `${BASE}/speech/live/events`;

export function cancelListening(): Promise<{ recording: boolean }> {
  return request<{ recording: boolean }>(`${BASE}/speech/listen/cancel`, { method: "POST" });
}
