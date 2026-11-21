import type { AvatarState } from "../lib/events";

interface Props {
  state: AvatarState;
  emotion: string | null;
  connected: boolean;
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

export function Presence({ state, emotion, connected }: Props) {
  return (
    <section className="panel presence" aria-label="Presence">
      <div className={`stage stage-${state}`}>
        <div className="aura" aria-hidden="true" />
        <div className="figure" aria-hidden="true">
          <div className="figure-head" />
          <div className="figure-body" />
        </div>
        <div className="stage-caption">
          <strong>{LABELS[state]}</strong>
          <span>{emotion ? `feeling ${emotion}` : "avatar renderer pending"}</span>
        </div>
      </div>

      <dl className="facts">
        <div>
          <dt>Agent</dt>
          <dd>Hera</dd>
        </div>
        <div>
          <dt>State</dt>
          <dd>{state}</dd>
        </div>
        <div>
          <dt>Emotion</dt>
          <dd>{emotion ?? "—"}</dd>
        </div>
        <div>
          <dt>Link</dt>
          <dd>{connected ? "live" : "offline"}</dd>
        </div>
      </dl>

      <p className="note">
        The Presence panel is a placeholder. It is driven by the same event contract the
        avatar renderer will consume, so swapping in Live2D changes nothing upstream.
      </p>
    </section>
  );
}
