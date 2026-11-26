import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  cancelListening,
  sendTurn,
  startListening,
  stopListening,
  type SessionInfo,
} from "../lib/api";
import type { Turn } from "../lib/events";
import { stopSpeech } from "../lib/speech";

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
  asrReady: boolean;
  onTitle: (title: string) => void;
  onListeningChange: (listening: boolean) => void;
}

export function ChatPanel({
  session,
  turns,
  stage,
  ready,
  asrReady,
  onTitle,
  onListeningChange,
}: Props) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const listeningRef = useRef(false);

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

  useEffect(() => {
    listeningRef.current = listening;
    onListeningChange(listening);
  }, [listening, onListeningChange]);

  // Leaving the panel must never leave the microphone running.
  useEffect(
    () => () => {
      if (listeningRef.current) void cancelListening().catch(() => undefined);
    },
    [],
  );

  async function dispatch(value: string) {
    if (!value.trim() || !session || !ready) return;

    stopSpeech();
    setError(null);
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", text: value }]);
    onTitle(value.slice(0, 48));

    try {
      await sendTurn(session.session_id, value);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Send failed");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const value = text.trim();
    if (!value) return;
    setText("");
    await dispatch(value);
  }

  async function toggleMic() {
    if (transcribing) return;

    if (listening) {
      setListening(false);
      setTranscribing(true);
      try {
        const { text: heard } = await stopListening();
        if (heard.trim()) {
          setText("");
          await dispatch(heard.trim());
        } else {
          setError("I didn't catch that — try again?");
        }
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not transcribe");
      } finally {
        setTranscribing(false);
      }
      return;
    }

    setError(null);
    try {
      await startListening();
      setListening(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Microphone unavailable");
    }
  }

  return (
    <section className="chat" aria-label="Conversation">
      <div className="chat-body">
        {messages.length === 0 ? (
          <div className="greeting">
            <p className="greeting-bubble">Hey. What's on your mind?</p>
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
        <button
          type="button"
          className={`icon-btn mic ${listening ? "mic-live" : ""} ${transcribing ? "mic-busy" : ""}`}
          onClick={toggleMic}
          disabled={!asrReady || !ready || transcribing}
          aria-pressed={listening}
          aria-label={listening ? "Stop and send" : "Speak"}
          title={
            asrReady
              ? listening
                ? "Stop and send"
                : "Speak to her"
              : "Microphone unavailable"
          }
        >
          {transcribing ? (
            <span className="mic-spinner" aria-hidden="true" />
          ) : (
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
              <rect x="9" y="3" width="6" height="11" rx="3" />
              <path d="M5.5 11a6.5 6.5 0 0 0 13 0" />
              <path d="M12 17.5V21" />
            </svg>
          )}
        </button>
        <input
          type="text"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={
            listening ? "Listening…" : ready ? "Type a message…" : "Brain not configured"
          }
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
