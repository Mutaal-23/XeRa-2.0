import type { Turn } from "../lib/events";

interface Props {
  turns: Turn[];
  ready: boolean;
}

export function Thread({ turns, ready }: Props) {
  return (
    <section className="panel thread" aria-label="Conversation">
      <div className="thread-head">
        <h2>Conversation</h2>
        <span className="muted">{turns.length} turns</span>
      </div>

      <div className="thread-body">
        {turns.length === 0 ? (
          <div className="empty">
            <p>Nothing here yet.</p>
            <p className="muted">
              A turn appears when the runtime emits <code>turn.started</code> and streams
              <code> turn.token</code> events. No runtime is connected in Phase 0.
            </p>
          </div>
        ) : (
          <ol className="turn-list">
            {turns.map((turn) => (
              <li key={turn.id} className={turn.done ? "turn" : "turn live"}>
                <span className="turn-id">{turn.id.slice(0, 8)}</span>
                <p>{turn.text || "…"}</p>
              </li>
            ))}
          </ol>
        )}
      </div>

      <div className="composer">
        <input
          type="text"
          placeholder={ready ? "Say something" : "Runtime not configured"}
          disabled={!ready}
          aria-label="Message"
        />
        <button type="button" className="send" disabled={!ready}>
          Send
        </button>
      </div>
    </section>
  );
}
