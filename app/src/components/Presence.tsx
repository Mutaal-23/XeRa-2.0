import { useState } from "react";
import type { Health } from "../lib/api";
import type { AvatarState } from "../lib/events";
import { AvatarStage } from "./AvatarStage";
import { PortraitAvatar } from "./PortraitAvatar";
import { VrmAvatar } from "./VrmAvatar";

interface Props {
  state: AvatarState;
  emotion: string | null;
  connected: boolean;
  health: Health | null;
  vrmUrl: string;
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

export function Presence({ state, emotion, connected, health, vrmUrl }: Props) {
  const caps = health?.capabilities;
  const [live2dFailed, setLive2dFailed] = useState(false);
  const [vrmFailed, setVrmFailed] = useState(false);
  const live2dUrl = import.meta.env.VITE_AVATAR_MODEL as string | undefined;
  return (
    <section className={`presence-panel stage-${state}`} aria-label="Presence">
      <div className="avatar-stage">
        <div className="aura" aria-hidden="true" />
        <div className="halo" aria-hidden="true" />
        {live2dUrl && !live2dFailed ? (
          <AvatarStage
            state={state}
            emotion={emotion}
            url={live2dUrl}
            onError={() => setLive2dFailed(true)}
          />
        ) : !vrmFailed ? (
          <VrmAvatar
            state={state}
            emotion={emotion}
            url={vrmUrl}
            onError={() => setVrmFailed(true)}
          />
        ) : (
          <PortraitAvatar state={state} emotion={emotion} />
        )}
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
