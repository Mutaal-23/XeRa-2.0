import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { reactToPoke, type Health } from "../lib/api";
import type { AvatarState } from "../lib/events";
import { enqueueSpeech } from "../lib/speech";
import { PortraitAvatar } from "./PortraitAvatar";
import { AvatarLoader } from "./AvatarLoader";

const VrmAvatar = lazy(() =>
  import("./VrmAvatar").then((module) => ({ default: module.VrmAvatar })),
);

const FALLBACK: Record<string, string> = {
  head: "Hey — mind the hair.",
  chest: "Hands, please.",
  arm: "That tickles.",
  body: "Mm? What is it?",
};

interface Props {
  state: AvatarState;
  emotion: string | null;
  gesture: { name: string; seq: number } | null;
  connected: boolean;
  health: Health | null;
  vrmUrl: string;
  name: string;
  agent: string;
  voice: string;
  sessionId: string | null;
  zoom: number;
  muted: boolean;
  onToggleMute: () => void;
  onZoom: (delta: number) => void;
  onExpand: () => void;
  floating?: boolean;
}

export function Presence({
  state,
  emotion,
  gesture,
  connected,
  health,
  vrmUrl,
  name,
  agent,
  voice,
  sessionId,
  zoom,
  muted,
  onToggleMute,
  onZoom,
  onExpand,
  floating = false,
}: Props) {
  const caps = health?.capabilities;
  const [bubble, setBubble] = useState<string | null>(null);
  const bubbleTimer = useRef<number | null>(null);
  const pokeBusy = useRef(false);
  const [vrmFailed, setVrmFailed] = useState(false);

  // A new outfit or agent is a new URL; give the renderer another chance.
  useEffect(() => {
    setVrmFailed(false);
  }, [vrmUrl]);

  // Touching her gets her own answer, with a canned line only as a fallback.
  async function react(region: string) {
    if (pokeBusy.current) return;
    pokeBusy.current = true;
    setBubble(FALLBACK[region] ?? FALLBACK.body);
    if (bubbleTimer.current) window.clearTimeout(bubbleTimer.current);
    bubbleTimer.current = window.setTimeout(() => setBubble(null), 4200);

    try {
      const { text } = await reactToPoke(region, agent, sessionId);
      setBubble(text);
      enqueueSpeech(text, voice);
    } catch {
      enqueueSpeech(FALLBACK[region] ?? FALLBACK.body, voice);
    } finally {
      window.setTimeout(() => {
        pokeBusy.current = false;
      }, 1200);
    }
  }

  useEffect(() => {
    if (!floating) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") void closeWindow();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [floating]);

  async function closeWindow() {
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      await invoke("close_avatar_window");
    } catch {
      window.close();
    }
  }

  async function expand() {
    if (floating) return;
    const bridge = (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
    if (bridge) {
      try {
        const { invoke } = await import("@tauri-apps/api/core");
        // Bind the floating window to this chat, otherwise it restores the
        // last session and the wrong companion.
        await invoke("open_avatar_window", { sessionId, agent });
        return;
      } catch {
        // Fall through to the in-window view.
      }
    }
    onExpand();
  }

  return (
    <section className={`presence-panel stage-${state}${floating ? " presence-floating" : ""}`} aria-label="Presence">
      {floating ? <div className="avatar-drag" data-tauri-drag-region aria-label="Drag to move" /> : null}
      <div className="avatar-stage">
        <div className="aura" aria-hidden="true" />
        <div className="halo" aria-hidden="true" />
        {!vrmFailed ? (
          <Suspense fallback={<AvatarLoader />}>
            <VrmAvatar
              state={state}
              emotion={emotion}
              gesture={gesture}
              url={vrmUrl}
              zoom={zoom}
              onError={() => setVrmFailed(true)}
              onZoom={onZoom}
              onPoke={react}
            />
          </Suspense>
        ) : (
          <PortraitAvatar state={state} emotion={emotion} />
        )}

        {bubble ? <p className="avatar-bubble">{bubble}</p> : null}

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
          {floating ? (
            <button type="button" onClick={() => void closeWindow()} aria-label="Close" title="Close">
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          ) : null}
          <button type="button" onClick={expand} aria-label="Avatar window" title="Open her in her own window">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M8 21H5a2 2 0 0 1-2-2v-3M16 21h3a2 2 0 0 0 2-2v-3" />
            </svg>
          </button>
        </div>
      </div>

      <footer className="presence-foot">
        <div className="presence-status">
          <span className={`dot ${connected ? "dot-live" : "dot-idle"}`} />
          <span>{name} {connected ? "Online" : "Offline"}</span>
        </div>
        <span className="divider" />
        <span className="mood-label">{emotion ?? "calm"}</span>
        <span className="divider" />
        <div className="presence-voice" title="Configured voice model">
          <span className="muted small">Voice</span>
          <span className="voice-name">{caps?.voice_model ?? "not set"}</span>
        </div>
      </footer>
    </section>
  );
}
