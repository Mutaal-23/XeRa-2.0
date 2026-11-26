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
  zoom: number;
  muted: boolean;
  onToggleMute: () => void;
  onZoom: (delta: number) => void;
  onExpand: () => void;
}

export function Presence({
  state,
  emotion,
  connected,
  health,
  vrmUrl,
  zoom,
  muted,
  onToggleMute,
  onZoom,
  onExpand,
}: Props) {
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
            zoom={zoom}
            onError={() => setVrmFailed(true)}
            onZoom={onZoom}
          />
        ) : (
          <PortraitAvatar state={state} emotion={emotion} />
        )}

        <div className="avatar-controls">
          <button
            type="button"
            onClick={onToggleMute}
            aria-label={muted ? "Unmute voice" : "Mute voice"}
            title={muted ? "Unmute voice" : "Mute voice"}
          >
            {muted ? (
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M11 5 6 9H3v6h3l5 4V5Z" />
                <path d="m16 9 5 6M21 9l-5 6" />
              </svg>
            ) : (
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M11 5 6 9H3v6h3l5 4V5Z" />
                <path d="M15.5 8.5a5 5 0 0 1 0 7M18 6a9 9 0 0 1 0 12" />
              </svg>
            )}
          </button>
          <button type="button" onClick={() => onZoom(-0.15)} aria-label="Zoom out" title="Zoom out">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M5 12h14" />
            </svg>
          </button>
          <button type="button" onClick={() => onZoom(0.15)} aria-label="Zoom in" title="Zoom in">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M12 5v14M5 12h14" />
            </svg>
          </button>
          <button type="button" onClick={onExpand} aria-label="Avatar only" title="Avatar only">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M8 21H5a2 2 0 0 1-2-2v-3M16 21h3a2 2 0 0 0 2-2v-3" />
            </svg>
          </button>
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
