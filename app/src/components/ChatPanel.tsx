import { useEffect, useRef, useState, type FormEvent } from "react";
import { sendTurn, type SessionInfo, type TurnOptions } from "../lib/api";
import type { Turn } from "../lib/events";

interface Msg {
  id: string;
  role: "user" | "assistant";
  text: string;
  done?: boolean;
}

interface Props {
  session: SessionInfo | null;
  turns: Turn[];
  stage: "thinking" | "speaking" | null;
  ready: boolean;
  onTitle: (title: string) => void;
}

const MODES: TurnOptions["mode"][] = ["normal", "work", "gentle"];

export function ChatPanel({ session, turns, stage, ready, onTitle }: Props) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [mode, setMode] = useState<TurnOptions["mode"]>("normal");
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setMessages((prev) => {
      const next = [...prev];
      for (const turn of turns) {
        const index = next.findIndex((message) => message.id === turn.id);
        if (index === -1) {
          next.push({ id: turn.id, role: "assistant", text: turn.text, done: turn.done });
        } else if (next[index].text !== turn.text || next[index].done !== turn.done) {
          next[index] = { ...next[index], text: turn.text, done: turn.done };
        }
      }
      return next;
    });
  }, [turns]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, stage]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const value = text.trim();
    if (!value || !session || !ready) return;

    setText("");
    setError(null);
    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: "user", text: value },
    ]);
    onTitle(value.slice(0, 48));

    try {
      await sendTurn(session.session_id, value, { mode });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Send failed");
    }
  }

  return (
    <section className="chat" aria-label="Conversation">
      <header className="chat-head">
        <div>
          <h1>
            Hello, I&apos;m <span className="accent">Hera</span>
          </h1>
          <p className="muted">Your companion — memory, reasoning and voice in one.</p>
        </div>
        <select
          className="mode-select"
          value={mode}
          onChange={(event) => setMode(event.target.value as TurnOptions["mode"])}
          aria-label="Turn mode"
        >
          {MODES.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      </header>

      <div className="chat-body">
        {messages.length === 0 ? (
          <div className="greeting">
            <span className="greeting-mark" aria-hidden="true" />
            <p className="greeting-bubble">How can I help you today?</p>
          </div>
        ) : (
          <ol className="messages">
            {messages.map((message) => (
              <li key={message.id} className={`message message-${message.role}`}>
                <div className="bubble">{message.text || "…"}</div>
                {message.role === "assistant" && !message.done ? (
                  <span className="typing" aria-label="replying">
                    <i />
                    <i />
                    <i />
                  </span>
                ) : null}
              </li>
            ))}
          </ol>
        )}
        {stage === "thinking" ? <p className="stage-note">Hera is thinking…</p> : null}
        <div ref={bottomRef} />
      </div>

      {error ? <p className="chat-error">{error}</p> : null}

      <form className="composer" onSubmit={submit}>
        <button type="button" className="icon-btn attach" disabled title="Attachments are coming">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
            <path d="M8.5 12.5 14 7a3 3 0 0 1 4.2 4.2l-7 7a5 5 0 0 1-7-7l7.3-7.3" />
          </svg>
        </button>
        <input
          type="text"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={ready ? "Type a message…" : "Brain not configured"}
          disabled={!ready}
          aria-label="Message"
        />
        <button type="submit" className="send" disabled={!ready || !text.trim()} aria-label="Send">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 19V5M6 11l6-6 6 6" />
          </svg>
        </button>
      </form>
    </section>
  );
}
