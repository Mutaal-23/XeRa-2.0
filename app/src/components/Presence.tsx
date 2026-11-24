import type { Health } from "../lib/api";
import type { AvatarState } from "../lib/events";

interface Props {
  state: AvatarState;
  emotion: string | null;
  connected: boolean;
  health: Health | null;
}

const LABELS: Record<AvatarState, string> = {
  idle: "Present",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
  interrupted: "Interrupted",
  working: "Working",
  error: "Needs attention",
};

export function Presence({ state, emotion, connected, health }: Props) {
  const caps = health?.capabilities;
  return (
    <section className={`presence-panel stage-${state}`} aria-label="Presence">
      <div className="avatar-stage">
        <div className="aura" aria-hidden="true" />
        <div className="halo" aria-hidden="true" />
        <div className="avatar">
          <span>H</span>
        </div>
        <div className="stage-caption">
          <strong>{LABELS[state]}</strong>
          <span>{emotion ? `feeling ${emotion}` : "avatar placeholder"}</span>
        </div>
      </div>

      <footer className="presence-foot">
        <div className="presence-status">
          <span className={`dot ${connected ? "dot-live" : "dot-idle"}`} />
          <span>Hera {connected ? "Online" : "Offline"}</span>
        </div>
        <span className="divider" />
        <div className="presence-voice" title="Configured voice model">
          <span className="muted small">Voice</span>
          <span className="voice-name">{caps?.voice_model ?? "not set"}</span>
        </div>
      </footer>
    </section>
  );
}
