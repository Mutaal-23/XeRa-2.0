import { useEffect, useRef, useState } from "react";
import {
  getAgents,
  getApprovals,
  getHealth,
  getJournal,
  getMemoryProfile,
  getTools,
  getWorkspaces,
  correctFact,
  launchWorkspace,
  resolveApproval,
  synthesizeSpeech,
  type AgentInfo,
  type Approval,
  type AuthStatus,
  type Fact,
  type Health,
  type JournalEntry,
  type SessionInfo,
  type ToolInfo,
  type VoiceOption,
  type WorkspacePreset,
} from "../lib/api";
import type { AvatarState } from "../lib/events";

function useLoad<T>(loader: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    loader()
      .then((value) => live && setData(value))
      .catch((cause) => live && setError(String(cause)));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tick]);

  return { data, error, reload: () => setTick((value) => value + 1) };
}

function Loading({ error }: { error: string | null }) {
  return <p className="muted small">{error ?? "Loading…"}</p>;
}

function Empty({ children }: { children: string }) {
  return <p className="muted small">{children}</p>;
}

export function MemoryPanel() {
  const profile = useLoad(getMemoryProfile);
  const journal = useLoad(() => getJournal(25));
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);

  async function saveFact(id: number) {
    const value = draft.trim();
    if (!value || saving) return;
    setSaving(true);
    try {
      await correctFact(id, value);
      setEditing(null);
      profile.reload();
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="stack">
      <section className="block">
        <div className="block-head">
          <h3>Known facts</h3>
          <button type="button" className="ghost-btn" onClick={profile.reload}>
            Refresh
          </button>
        </div>
        {profile.error ? <Loading error={profile.error} /> : null}
        {profile.data && profile.data.facts.length === 0 ? (
          <Empty>No facts yet. She learns them from conversation.</Empty>
        ) : null}
        <ul className="rows">
          {(profile.data?.facts as Fact[] | undefined)?.map((fact) => (
            <li key={fact.id} className="row">
              <span className="row-key">{fact.attribute}</span>
              {editing === fact.id ? (
                <>
                  <input
                    className="fact-edit"
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    aria-label={`Correct ${fact.attribute}`}
                  />
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => void saveFact(fact.id)}
                    disabled={saving || !draft.trim()}
                  >
                    Save
                  </button>
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => setEditing(null)}
                    disabled={saving}
                  >
                    Cancel
                  </button>
                </>
              ) : (
                <>
                  <span className="row-value">{fact.value}</span>
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => {
                      setEditing(fact.id);
                      setDraft(fact.value);
                    }}
                  >
                    Edit
                  </button>
                </>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section className="block">
        <div className="block-head">
          <h3>Journal</h3>
          <button type="button" className="ghost-btn" onClick={journal.reload}>
            Refresh
          </button>
        </div>
        {journal.error ? <Loading error={journal.error} /> : null}
        {journal.data && journal.data.entries.length === 0 ? (
          <Empty>Nothing journalled yet.</Empty>
        ) : null}
        <ul className="journal">
          {(journal.data?.entries as JournalEntry[] | undefined)?.map((entry) => (
            <li key={entry.id}>
              <span className="muted small">{entry.agent_id} · {entry.created_at}</span>
              <p>{entry.entry.slice(0, 240)}</p>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

interface ThinkingProps {
  health: Health | null;
  stage: "thinking" | "speaking" | null;
  state: AvatarState;
}

const ROUTES = [
  ["gentle", "Voice only", "Her own mind, softest tone."],
  ["normal", "Voice only", "She answers directly in her voice."],
  ["work", "Brain → Voice", "The brain reasons; the voice renders."],
  ["complex", "Brain → Voice", "Auto-detected from the message."],
];

export function ThinkingPanel({ health, stage, state }: ThinkingProps) {
  const caps = health?.capabilities;
  return (
    <div className="stack">
      <section className="block">
        <h3>Current state</h3>
        <ul className="rows">
          <li className="row">
            <span className="row-key">Stage</span>
            <span className="row-value">{stage ?? state}</span>
          </li>
          <li className="row">
            <span className="row-key">Brain</span>
            <span className="row-value">{caps?.llm_model ?? "—"}</span>
          </li>
          <li className="row">
            <span className="row-key">Voice</span>
            <span className="row-value">{caps?.voice_model ?? "—"}</span>
          </li>
          <li className="row">
            <span className="row-key">Brain ready</span>
            <span className="row-value">{caps?.brain_ready ?? caps?.llm_configured ? "yes" : "no"}</span>
          </li>
        </ul>
      </section>

      <section className="block">
        <h3>Routing</h3>
        <p className="muted small">
          Two minds: the brain reasons and never speaks; the voice renders and never
          decides facts. Work and complex turns consult the brain first.
        </p>
        <ul className="rows">
          {ROUTES.map(([mode, path, note]) => (
            <li key={mode} className="row row-tall">
              <span className="row-key">{mode}</span>
              <span>
                <strong>{path}</strong>
                <span className="muted small"> — {note}</span>
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

export function AgentsPanel() {
  const { data, error, reload } = useLoad(getAgents);
  return (
    <div className="stack">
      <div className="block-head">
        <h3>Roster</h3>
        <button type="button" className="ghost-btn" onClick={reload}>
          Refresh
        </button>
      </div>
      {error ? <Loading error={error} /> : null}
      <ul className="cards">
        {(data?.agents as AgentInfo[] | undefined)?.map((agent) => (
          <li key={agent.name} className="agent-card">
            <div className="agent-avatar">{agent.name.slice(0, 1)}</div>
            <div>
              <strong>{agent.name}</strong>
              <span className="muted small"> · {agent.role}{agent.relation ? ` · ${agent.relation}` : ""}</span>
              <p className="mono small">{agent.model}</p>
            </div>
            <span className="tag">{agent.lane}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

interface VoiceProps {
  health: Health | null;
  voices: VoiceOption[];
  selected: Record<string, string>;
  muted: boolean;
  onSelect: (next: Record<string, string>) => void;
}

export function VoicePanel({ health, voices, selected, muted, onSelect }: VoiceProps) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const previewUrl = useRef<string | null>(null);
  const runRef = useRef(0);
  const caps = health?.capabilities;

  function stopPreview() {
    const audio = audioRef.current;
    audioRef.current = null;
    if (audio) {
      audio.pause();
      audio.removeAttribute("src");
      audio.load();
    }
    if (previewUrl.current) {
      URL.revokeObjectURL(previewUrl.current);
      previewUrl.current = null;
    }
  }

  // Muting or closing the panel must silence a sample that is still in flight.
  useEffect(() => {
    if (!muted) return;
    runRef.current += 1;
    stopPreview();
    setBusy(false);
    setNote(null);
  }, [muted]);

  useEffect(
    () => () => {
      runRef.current += 1;
      stopPreview();
    },
    [],
  );

  async function speak(voice?: string) {
    if (muted) return;
    const run = ++runRef.current;
    stopPreview();
    setBusy(true);
    setNote(null);
    try {
      const blob = await synthesizeSpeech("Hello. This is how I sound.", voice);
      // The voice was muted or another sample started while this one rendered.
      if (run !== runRef.current) return;
      const url = URL.createObjectURL(blob);
      previewUrl.current = url;
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => {
        if (audioRef.current === audio) {
          audioRef.current = null;
          if (previewUrl.current === url) {
            URL.revokeObjectURL(url);
            previewUrl.current = null;
          }
        }
      };
      await audio.play();
      if (run !== runRef.current) return;
      setNote("Playing a local sample.");
    } catch (cause) {
      if (run === runRef.current) {
        setNote(cause instanceof Error ? cause.message : "Speech unavailable");
      }
    } finally {
      if (run === runRef.current) setBusy(false);
    }
  }

  return (
    <div className="stack">
      <section className="block">
        <h3>Voice lane</h3>
        <ul className="rows">
          <li className="row">
            <span className="row-key">Renderer</span>
            <span className="row-value">{caps?.voice_model ?? "not set"}</span>
          </li>
          <li className="row">
            <span className="row-key">Status</span>
            <span className="row-value">{caps?.voice ?? "—"}</span>
          </li>
          <li className="row">
            <span className="row-key">Speech</span>
            <span className="row-value">{caps ? "Piper (local)" : "—"}</span>
          </li>
        </ul>
      </section>
      {(["hera", "xeno"] as const).map((agent) => (
        <section className="block" key={agent}>
          <h3>{agent === "hera" ? "Hera voices" : "Xeno voices"}</h3>
          <ul className="rows">
            {voices.filter((voice) => voice.agent === agent).map((voice) => (
              <li className="row" key={voice.id}>
                <span className="row-value">{voice.name}</span>
                <button
                  type="button"
                  className="ghost-btn"
                  disabled={!voice.available || busy}
                  onClick={() => void speak(voice.id)}
                >
                  Sample
                </button>
                <button
                  type="button"
                  className={selected[agent] === voice.id ? "primary-btn" : "ghost-btn"}
                  disabled={!voice.available}
                  onClick={() => onSelect({ [agent]: voice.id })}
                >
                  {selected[agent] === voice.id ? "Selected" : "Use"}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <section className="block">
        <h3>Test</h3>
        <p className="muted small">
          Renders on this machine with Piper. Audio never leaves the device.
        </p>
        <button type="button" className="primary-btn" onClick={() => void speak(selected.hera)} disabled={busy}>
          {busy ? "Rendering…" : "Play a sample"}
        </button>
        {note ? <p className="muted small">{note}</p> : null}
      </section>
    </div>
  );
}

export function WorkspacesPanel() {
  const { data, error, reload } = useLoad(getWorkspaces);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  async function launch(preset: WorkspacePreset) {
    setBusy(preset.id);
    setNote(null);
    try {
      const result = await launchWorkspace(preset.id);
      setNote(`Opened ${result.name}.`);
    } catch (cause) {
      setNote(cause instanceof Error ? cause.message : "Workspace launch failed");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="stack">
      <section className="block">
        <h3>Workspaces</h3>
        <p className="muted small">Presets live in <code>config/workspaces.yaml</code>.</p>
        {error ? <Loading error={error} /> : null}
        {data?.workspaces.length === 0 ? (
          <p className="muted small">No presets yet. Add a workspace to the config file, then reload.</p>
        ) : null}
        <ul className="rows">
          {data?.workspaces.map((preset) => (
            <li className="row" key={preset.id}>
              <span className="row-value">
                {preset.name}
                <small className="muted">{preset.cwd}</small>
              </span>
              <button
                type="button"
                className="primary-btn"
                disabled={!preset.cwd_available || busy !== null}
                onClick={() => void launch(preset)}
              >
                {busy === preset.id ? "Opening…" : "Open"}
              </button>
            </li>
          ))}
        </ul>
        {note ? <p className="muted small">{note}</p> : null}
        <button type="button" className="ghost-btn" onClick={reload}>Reload presets</button>
      </section>
    </div>
  );
}

function approvalExpiry(approval: Approval): { expired: boolean; label: string } {
  if (approval.status !== "pending") return { expired: true, label: approval.status };
  if (!approval.expires_at) return { expired: false, label: "" };
  const at = new Date(approval.expires_at).getTime();
  if (Number.isNaN(at)) return { expired: false, label: "" };
  const left = at - Date.now();
  if (left <= 0) return { expired: true, label: "expired" };
  const minutes = Math.ceil(left / 60000);
  return { expired: false, label: minutes <= 90 ? `expires in ${minutes} min` : "" };
}

export function ToolsPanel({
  onResume,
  canResume,
}: {
  onResume: (id: number) => void | Promise<void>;
  canResume?: () => boolean;
}) {
  const tools = useLoad(getTools);
  const approvals = useLoad(getApprovals);
  const [note, setNote] = useState<string | null>(null);

  async function decide(approval: Approval, decision: "approve" | "deny") {
    if (decision === "approve" && canResume && !canResume()) {
      // Resolving now would leave the approved turn with no stream to run it.
      setNote("Wait for the current reply to finish first.");
      return;
    }
    try {
      const result = await resolveApproval(approval.id, decision);
      if (result.status === "expired") {
        setNote("That approval has expired.");
        approvals.reload();
        return;
      }
      setNote(`Approval ${approval.id} ${decision}d.`);
      approvals.reload();
      if (decision === "approve") {
        // Resolving only records the decision; the interrupted turn continues
        // on the resume stream, which the chat panel renders.
        await onResume(approval.id);
      }
    } catch (cause) {
      setNote(cause instanceof Error ? cause.message : "Failed");
    }
  }

  return (
    <div className="stack">
      <section className="block">
        <div className="block-head">
          <h3>Pending approvals</h3>
          <button type="button" className="ghost-btn" onClick={approvals.reload}>
            Refresh
          </button>
        </div>
        {approvals.error ? <Loading error={approvals.error} /> : null}
        {approvals.data && approvals.data.approvals.length === 0 ? (
          <Empty>Nothing waiting. Camera and network tools ask first.</Empty>
        ) : null}
        <ul className="rows">
          {(approvals.data?.approvals as Approval[] | undefined)?.map((approval) => {
            const expiry = approvalExpiry(approval);
            return (
              <li key={approval.id} className="row row-tall">
                <span>
                  <strong>{approval.tool}</strong>
                  <span className="muted small"> — {approval.subject}</span>
                  {expiry.label ? (
                    <span className="muted small"> · {expiry.label}</span>
                  ) : null}
                </span>
                <span className="row-actions">
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => decide(approval, "deny")}
                    disabled={expiry.expired}
                  >
                    Deny
                  </button>
                  <button
                    type="button"
                    className="primary-btn small"
                    onClick={() => decide(approval, "approve")}
                    disabled={expiry.expired}
                  >
                    Approve
                  </button>
                </span>
              </li>
            );
          })}
        </ul>
        {note ? <p className="muted small">{note}</p> : null}
      </section>

      <section className="block">
        <h3>Available tools</h3>
        {tools.error ? <Loading error={tools.error} /> : null}
        <ul className="cards">
          {(tools.data?.tools as ToolInfo[] | undefined)?.map((tool) => (
            <li key={tool.name} className="tool-card">
              <div>
                <strong>{tool.name}</strong>
                <p className="muted small">{tool.description}</p>
              </div>
              <div className="tags">
                {tool.permissions.map((permission) => (
                  <span key={permission} className="tag">{permission}</span>
                ))}
                {tool.requires_approval ? <span className="tag tag-warn">approval</span> : null}
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

interface SettingsProps {
  health: Health | null;
  session: SessionInfo | null;
  theme: "dark" | "light";
  auth: AuthStatus | null;
  onToggleTheme: () => void;
  onRefresh: () => void;
  onLogout: () => void;
}

export function SettingsPanel({
  health,
  session,
  theme,
  auth,
  onToggleTheme,
  onRefresh,
  onLogout,
}: SettingsProps) {
  const caps = health?.capabilities;
  return (
    <div className="stack">
      <section className="block">
        <div className="block-head">
          <h3>Service</h3>
          <button type="button" className="ghost-btn" onClick={onRefresh}>
            Refresh
          </button>
        </div>
        <ul className="rows">
          <li className="row"><span className="row-key">Version</span><span className="row-value">{health?.version ?? "—"}</span></li>
          <li className="row"><span className="row-key">Env</span><span className="row-value">{health?.env ?? "—"}</span></li>
          <li className="row"><span className="row-key">Mode</span><span className="row-value">{caps?.upstream_configured ? "Shared VM" : "Local"}</span></li>
          <li className="row"><span className="row-key">Upstream</span><span className="row-value mono">{caps?.upstream_url ?? "—"}</span></li>
          <li className="row"><span className="row-key">Session</span><span className="row-value mono">{session?.session_id ?? "—"}</span></li>
          <li className="row"><span className="row-key">Brain</span><span className="row-value">{caps?.upstream_configured ? "VM" : caps?.llm_model ?? "—"}</span></li>
          <li className="row"><span className="row-key">Voice</span><span className="row-value">{caps?.voice_model ?? "—"}</span></li>
          <li className="row"><span className="row-key">Lens</span><span className="row-value">{caps?.lens_shared ? "shared key" : "OpenRouter"}</span></li>
        </ul>
        {caps?.upstream_configured ? (
          <p className="muted small">
            Conversations are shared with the VM. Model-invoked screen, camera,
            workspace and code tools run there; use Local mode for desktop-host actions.
          </p>
        ) : null}
      </section>

      <section className="block">
        <h3>Access</h3>
        {auth?.required ? (
          <ul className="rows">
            <li className="row">
              <span className="row-key">Web session</span>
              <span className="row-value">{auth.authenticated ? "signed in" : "signed out"}</span>
              <span className="row-actions">
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={onLogout}
                  disabled={!auth.authenticated}
                >
                  Sign out
                </button>
              </span>
            </li>
          </ul>
        ) : (
          <p className="muted small">No token is required on this machine.</p>
        )}
      </section>

      <section className="block">
        <h3>Appearance</h3>
        <button type="button" className="primary-btn" onClick={onToggleTheme}>
          Switch to {theme === "dark" ? "light" : "dark"} mode
        </button>
      </section>
    </div>
  );
}

export function useHealth() {
  return useLoad(getHealth);
}
