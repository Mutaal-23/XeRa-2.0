import { useEffect, useRef, useState } from "react";
import {
  getAgents,
  getApprovals,
  getTools,
  getWorkspaces,
  launchWorkspace,
  resolveApproval,
  synthesizeSpeech,
  type AgentInfo,
  type Approval,
  type AuthStatus,
  type Health,
  type ToolInfo,
  type VoiceOption,
  type WorkspacePreset,
} from "../lib/api";
import type { Companion } from "./ChatPanel";
import { isPreviewActive, playClip, stopSpeech } from "../lib/speech";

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

interface AgentsProps {
  agent: Companion;
  working: boolean;
  onAgent: (agent: Companion) => void;
}

const FALLBACK_ROSTER = [
  { name: "Hera", relation: "main agent", role: "chief_of_staff", lane: "hera", model: "—" },
  { name: "Xeno", relation: "younger brother", role: "technical_specialist", lane: "xeno", model: "—" },
];

export function AgentsPanel({ agent, working, onAgent }: AgentsProps) {
  const { data, error, reload } = useLoad(getAgents);
  const roster = (data?.agents as AgentInfo[] | undefined) ?? FALLBACK_ROSTER;

  return (
    <div className="stack">
      <section className="block">
        <h3>Talk to</h3>
        <div className="agent-switch">
          {(["hera", "xeno"] as const).map((id) => (
            <button
              key={id}
              type="button"
              className={`agent-switch-btn ${agent === id ? "active" : ""}`}
              onClick={() => onAgent(id)}
              aria-pressed={agent === id}
            >
              <span className={`agent-dot agent-${id}`} aria-hidden="true" />
              {id === "hera" ? "Hera" : "Xeno"}
            </button>
          ))}
        </div>
      </section>

      <section className="block">
        <div className="block-head">
          <h3>Agent tree</h3>
          <button type="button" className="ghost-btn" onClick={reload}>
            Refresh
          </button>
        </div>
        {error ? <Loading error={error} /> : null}
        <ul className="agent-tree">
          {roster.map((entry) => {
            const id = entry.name.toLowerCase();
            const isActive = id === agent;
            const status = isActive && working ? "working" : isActive ? "active" : "idle";
            return (
              <li key={entry.name} className={`tree-node tree-${status}`}>
                <span className="tree-avatar" aria-hidden="true">{entry.name.slice(0, 1)}</span>
                <span className="tree-main">
                  <strong>{entry.name}</strong>
                  <span className="muted small">
                    {entry.role.replace(/_/g, " ")}
                    {entry.relation ? ` · ${entry.relation.replace(/_/g, " ")}` : ""}
                  </span>
                </span>
                <span className={`state-pill state-${status}`}>{status}</span>
              </li>
            );
          })}
        </ul>
        <p className="muted small">
          Active is the companion you are talking to. Working means a reply is in
          flight. Everyone else is idle.
        </p>
      </section>
    </div>
  );
}

interface VoiceProps {
  health: Health | null;
  voices: VoiceOption[];
  selected: Record<string, string>;
  muted: boolean;
  onSelect: (next: Record<string, string>) => void;
  onToggleMuted: () => void;
}

export function VoicePanel({
  health,
  voices,
  selected,
  muted,
  onSelect,
  onToggleMuted,
}: VoiceProps) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const runRef = useRef(0);
  const caps = health?.capabilities;

  // Muting or closing the panel must silence a sample that is still in flight.
  useEffect(() => {
    if (!muted) return;
    runRef.current += 1;
    if (isPreviewActive()) stopSpeech();
    setBusy(false);
    setNote(null);
  }, [muted]);

  useEffect(
    () => () => {
      runRef.current += 1;
      // Only a sample owns the speakers here; closing the drawer must not cut
      // off an answer that is still being spoken.
      if (isPreviewActive()) stopSpeech();
    },
    [],
  );

  async function speak(voice?: string) {
    if (muted) return;
    const run = ++runRef.current;
    setBusy(true);
    setNote(null);
    try {
      const blob = await synthesizeSpeech("Hello. This is how I sound.", voice);
      // The voice was muted or another sample started while this one rendered.
      if (run !== runRef.current) return;
      // One playback path for the whole app: the shared element, and no
      // second voice layered under a sentence she is already saying.
      if (!playClip(blob)) {
        setNote("Voice is muted.");
        return;
      }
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
        <div className="block-head">
          <h3>Voice lane</h3>
          <button
            type="button"
            className={`switch ${muted ? "" : "on"}`}
            role="switch"
            aria-label="Voice"
            aria-checked={!muted}
            onClick={onToggleMuted}
          >
            {muted ? "Muted" : "On"}
          </button>
        </div>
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
            <span className="row-value">{caps ? "Piper · local" : "—"}</span>
          </li>
        </ul>
      </section>

      {(["hera", "xeno"] as const).map((voiceAgent) => {
        const options = voices.filter((voice) => voice.agent === voiceAgent);
        return (
          <section className="block" key={voiceAgent}>
            <h3>{voiceAgent === "hera" ? "Hera" : "Xeno"}</h3>
            {options.length === 0 ? (
              <Empty>No voices configured for this lane.</Empty>
            ) : (
              <ul className="rows">
                {options.map((voice) => {
                  const isSelected = selected[voiceAgent] === voice.id;
                  return (
                    <li className="row" key={voice.id}>
                      <button
                        type="button"
                        className={`voice-pick ${isSelected ? "voice-pick-active" : ""}`}
                        disabled={!voice.available}
                        onClick={() => onSelect({ [voiceAgent]: voice.id })}
                        aria-pressed={isSelected}
                      >
                        {voice.name}
                      </button>
                      <button
                        type="button"
                        className="ghost-btn"
                        disabled={!voice.available || busy || muted}
                        onClick={() => void speak(voice.id)}
                      >
                        Sample
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        );
      })}

      <section className="block">
        <button
          type="button"
          className="primary-btn"
          onClick={() => void speak(selected.hera)}
          disabled={busy || muted}
        >
          {busy ? "Rendering…" : "Play a sample"}
        </button>
        {note ? <p className="muted small">{note}</p> : null}
        <p className="muted small">Renders on this machine. Audio never leaves the device.</p>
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
        <div className="block-head">
          <h3>Workspaces</h3>
          <button type="button" className="ghost-btn" onClick={reload}>
            Reload
          </button>
        </div>
        {error ? <Loading error={error} /> : null}
        {data?.workspaces.length === 0 ? (
          <p className="muted small">No presets yet. Add a workspace to the config file, then reload.</p>
        ) : null}
        <div className="workspace-list">
          {data?.workspaces.map((preset) => (
            <article
              className={`workspace-card ${busy === preset.id ? "is-active" : ""}`}
              key={preset.id}
            >
              <div className="workspace-head">
                <strong>{preset.name}</strong>
                <span className="tag">{preset.apps.length} apps</span>
              </div>
              <p className="mono small workspace-path">{preset.cwd}</p>
              <div className="tags">
                {preset.apps.map((app) => (
                  <span key={app.desktop_id} className="tag">{app.name}</span>
                ))}
              </div>
              <button
                type="button"
                className="primary-btn"
                disabled={!preset.cwd_available || busy !== null}
                onClick={() => void launch(preset)}
              >
                {busy === preset.id ? "Opening…" : "Open"}
              </button>
            </article>
          ))}
        </div>
        {note ? <p className="muted small">{note}</p> : null}
        <p className="muted small">Presets live in <code>config/workspaces.yaml</code>.</p>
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
  const [expanded, setExpanded] = useState<string | null>(null);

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
              <li
                key={approval.id}
                className={`row row-tall approval-row ${expiry.expired ? "is-expired" : "is-active"}`}
              >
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
        <ul className="tool-list">
          {(tools.data?.tools as ToolInfo[] | undefined)?.map((tool) => {
            const open = expanded === tool.name;
            return (
              <li key={tool.name} className={`tool-item ${open ? "is-active" : ""}`}>
                <button
                  type="button"
                  className="tool-item-head"
                  aria-expanded={open}
                  onClick={() => setExpanded(open ? null : tool.name)}
                >
                  <span className="tool-item-name">
                    <strong>{tool.name}</strong>
                    <span className="muted small">{tool.description}</span>
                  </span>
                  <span className={`state-pill ${tool.requires_approval ? "state-active" : "state-idle"}`}>
                    {tool.requires_approval ? "approval" : "free"}
                  </span>
                </button>
                {open ? (
                  <div className="tool-item-body">
                    <div className="tags">
                      {tool.permissions.map((permission) => (
                        <span key={permission} className="tag">{permission}</span>
                      ))}
                      <span className="tag">{tool.reversible ? "reversible" : "not reversible"}</span>
                    </div>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}

interface SettingsProps {
  theme: "dark" | "light";
  muted: boolean;
  auth: AuthStatus | null;
  onToggleTheme: () => void;
  onToggleMuted: () => void;
  onLogout: () => void;
  onKillSwitch: () => Promise<void> | void;
}

export function SettingsPanel({
  theme,
  muted,
  auth,
  onToggleTheme,
  onToggleMuted,
  onLogout,
  onKillSwitch,
}: SettingsProps) {
  const [killing, setKilling] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function kill() {
    if (killing) return;
    setKilling(true);
    setNote(null);
    try {
      await onKillSwitch();
      setNote("Stopped all turns, speech and live listening.");
    } finally {
      setKilling(false);
    }
  }

  return (
    <div className="stack">
      <section className="block">
        <h3>Preferences</h3>
        <ul className="rows">
          <li className="row">
            <span>Light theme</span>
            <button
              type="button"
              className={`switch ${theme === "light" ? "on" : ""}`}
              role="switch"
              aria-label="Light theme"
              aria-checked={theme === "light"}
              onClick={onToggleTheme}
            >
              {theme === "light" ? "On" : "Off"}
            </button>
          </li>
          <li className="row">
            <span>Voice</span>
            <button
              type="button"
              className={`switch ${muted ? "" : "on"}`}
              role="switch"
              aria-label="Voice"
              aria-checked={!muted}
              onClick={onToggleMuted}
            >
              {muted ? "Muted" : "On"}
            </button>
          </li>
        </ul>
      </section>

      <section className="block">
        <h3>Emergency</h3>
        <p className="muted small">
          Immediately cancels active turns, stops speech and leaves live mode.
        </p>
        <button
          type="button"
          className="kill-switch"
          onClick={() => void kill()}
          disabled={killing}
        >
          {killing ? "Stopping…" : "Kill Switch"}
        </button>
        {note ? <p className="muted small">{note}</p> : null}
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
    </div>
  );
}
