import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  cancelListening,
  cancelTurn,
  getHistory,
  liveEventsUrl,
  muteLive,
  resolveApproval,
  resumeApproval,
  sendTurn,
  startListening,
  startLive,
  stopListening,
  stopLive,
  transcribeSpeech,
  uploadDocument,
  type SessionInfo,
} from "../lib/api";
import type { GeneratedImage, HeraEvent, Turn } from "../lib/events";
import type { Activity } from "../lib/useTimeline";
import { speechState, stopSpeech } from "../lib/speech";

interface Msg {
  id: string;
  role: "user" | "assistant";
  text: string;
  done?: boolean;
  image?: GeneratedImage;
}

function ImageCard({ image }: { image: GeneratedImage }) {
  const [status, setStatus] = useState<"loading" | "loaded" | "error">("loading");
  return (
    <figure className="image-card">
      {status === "error" ? (
        <span className="image-error">Image unavailable</span>
      ) : (
        <>
          {status === "loading" ? <span className="image-loading">Loading image…</span> : null}
          <img
            src={image.url}
            alt={image.alt}
            loading="lazy"
            onLoad={() => setStatus("loaded")}
            onError={() => setStatus("error")}
            className={status === "loaded" ? "image-loaded" : ""}
          />
        </>
      )}
      <figcaption>{image.alt}</figcaption>
    </figure>
  );
}

function MessageBody({ text }: { text: string }) {
  const match = text.match(/^\s*(\([^()\n]{1,160}\)|\*[^*\n]{1,160}\*)\s*(?:\n+|$)/);
  if (!match) return <>{text}</>;
  const rest = text.slice(match[0].length);
  return (
    <>
      <span className="stage-direction">{match[1]}</span>
      {rest ? <span>{rest}</span> : null}
    </>
  );
}

export type Companion = "hera" | "xeno";

const COMPANIONS: Array<{ id: Companion; name: string; note: string }> = [
  { id: "hera", name: "Hera", note: "with you" },
  { id: "xeno", name: "Xeno", note: "technical" },
];

const IN_TAURI =
  typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

interface Props {
  session: SessionInfo | null;
  agent: Companion;
  onAgent: (agent: Companion) => void;
  turns: Turn[];
  activity: Activity | null;
  ready: boolean;
  reminders: Array<{ id: number; text: string }>;
  pendingApproval: { id: number; tool: string } | null;
  asrReady: boolean;
  onTitle: (title: string) => void;
  onEvent: (event: HeraEvent) => void;
  onListeningChange: (listening: boolean) => void;
}

export function ChatPanel({
  session,
  agent,
  onAgent,
  turns,
  activity,
  ready,
  reminders,
  pendingApproval,
  asrReady,
  onTitle,
  onEvent,
  onListeningChange,
}: Props) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [attachment, setAttachment] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [listening, setListening] = useState(false);
  const [live, setLive] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [approvalBusy, setApprovalBusy] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const listeningRef = useRef(false);
  const sessionId = session?.session_id ?? null;
  const generating = turns.some((turn) => !turn.done);
  const liveSource = useRef<EventSource | null>(null);
  const liveQueue = useRef<string[]>([]);
  const queueRunning = useRef(false);
  const turnController = useRef<AbortController | null>(null);
  const activeTurn = useRef<string | null>(null);
  const mediaRecorder = useRef<MediaRecorder | null>(null);
  const mediaStream = useRef<MediaStream | null>(null);
  const mediaChunks = useRef<Blob[]>([]);

  // Restore the stored transcript so a reload or an old chat is not empty.
  useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;
    void getHistory(sessionId, "web")
      .then(({ messages }) => {
        if (cancelled) return;
        setMessages((prev) => {
          if (prev.length) return prev;
          return messages
            .filter((message) => message.content.trim() || message.media_id)
            .map((message) => ({
              id: `m-${message.id}`,
              role: message.role,
              text: message.content,
              done: true,
              image: message.media_id
                ? {
                    id: message.media_id,
                    url: `/api/v1/media/${message.media_id}`,
                    alt: message.media_alt || "Generated image",
                    media_type: message.media_type || undefined,
                  }
                : undefined,
            }));
        });
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  useEffect(() => {
    setMessages((prev) => {
      const next = [...prev];
      for (const turn of turns) {
        const index = next.findIndex((message) => message.id === turn.id);
        if (index === -1) {
          next.push({ id: turn.id, role: "assistant", text: turn.text, done: turn.done, image: turn.image });
        } else if (next[index].text !== turn.text || next[index].done !== turn.done || next[index].image !== turn.image) {
          next[index] = { ...next[index], text: turn.text, done: turn.done, image: turn.image };
        }
      }
      return next;
    });
  }, [turns]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, activity]);

  useEffect(() => {
    listeningRef.current = listening;
    onListeningChange(listening);
  }, [listening, onListeningChange]);

  // Live mode: her own voice must never be transcribed back. The service
  // drops microphone audio while an utterance is playing.
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => {
      void muteLive(speechState.playing).catch(() => undefined);
    }, 300);
    return () => {
      window.clearInterval(timer);
      void muteLive(false).catch(() => undefined);
    };
  }, [live]);

  // Leaving the panel must never leave the microphone running.
  useEffect(
    () => () => {
      if (listeningRef.current) void cancelListening().catch(() => undefined);
      if (liveSource.current) {
        liveSource.current.close();
        void stopLive().catch(() => undefined);
      }
      if (mediaRecorder.current && mediaRecorder.current.state !== "inactive") {
        mediaRecorder.current.stop();
      }
      mediaStream.current?.getTracks().forEach((track) => track.stop());
    },
    [],
  );

  async function dispatch(value: string) {
    if (!value.trim() || !session || !ready) return;

    stopSpeech();
    setError(null);
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", text: value }]);
    onTitle(value.slice(0, 48));
    const controller = new AbortController();
    turnController.current = controller;

    try {
      await sendTurn(
        session.session_id,
        value,
        { agent },
        (event) => {
          if (event.type === "turn.started" && event.turn_id) activeTurn.current = event.turn_id;
          if (event.type === "turn.ended") activeTurn.current = null;
          onEvent(event);
        },
        controller.signal,
      );
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === "AbortError")) {
        setError(cause instanceof Error ? cause.message : "Send failed");
      }
    } finally {
      if (turnController.current === controller) {
        turnController.current = null;
        activeTurn.current = null;
      }
    }
  }

  function interruptTurn() {
    stopSpeech();
    const turnId = activeTurn.current;
    turnController.current?.abort();
    if (turnId) void cancelTurn(turnId).catch(() => undefined);
  }

  /** Live segments are answered one at a time, in the order spoken. */
  async function enqueueTurn(value: string) {
    liveQueue.current.push(value);
    if (queueRunning.current) return;
    queueRunning.current = true;
    try {
      while (liveQueue.current.length) {
        const next = liveQueue.current.shift();
        if (!next) break;
        await dispatch(next);
      }
    } finally {
      queueRunning.current = false;
    }
  }

  async function toggleLive() {
    if (live) {
      liveSource.current?.close();
      liveSource.current = null;
      setLive(false);
      setListening(false);
      await stopLive().catch(() => undefined);
      return;
    }

    setError(null);
    stopSpeech();
    try {
      await startLive();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Microphone unavailable");
      return;
    }

    const source = new EventSource(liveEventsUrl);
    source.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data) as { type: string; text?: string };
        if (event.type === "text" && event.text?.trim()) void enqueueTurn(event.text.trim());
      } catch {
        // Ignore malformed frames.
      }
    };
    source.onerror = () => {
      // The stream ends when the service stops; drop the mode with it.
      if (source.readyState === EventSource.CLOSED) {
        liveSource.current = null;
        setLive(false);
        setListening(false);
      }
    };
    liveSource.current = source;
    setLive(true);
    setListening(true);
  }

  async function decideApproval(decision: "approve" | "deny") {
    if (!pendingApproval || approvalBusy) return;
    setApprovalBusy(true);
    setError(null);
    try {
      await resolveApproval(pendingApproval.id, decision);
      if (decision === "approve") await resumeApproval(pendingApproval.id, onEvent);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Approval failed");
    } finally {
      setApprovalBusy(false);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const value = text.trim();
    if ((!value && !attachment) || !ready || uploading) return;
    setText("");
    let filename = "the document";
    if (attachment) {
      const file = attachment;
      filename = file.name;
      setAttachment(null);
      setUploading(true);
      try {
        await uploadDocument(file, agent);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Document upload failed");
        setUploading(false);
        return;
      }
      setUploading(false);
    }
    await dispatch(value || `Summarize ${filename ?? "the document"}.`);
  }

  async function toggleMic() {
    if (transcribing) return;

    if (!IN_TAURI) {
      // Phone/browser: record locally with MediaRecorder and upload the clip.
      if (listening) {
        setListening(false);
        if (mediaRecorder.current && mediaRecorder.current.state !== "inactive") {
          mediaRecorder.current.stop();
        }
        return;
      }

      setError(null);
      stopSpeech();
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
          ? "audio/webm;codecs=opus"
          : MediaRecorder.isTypeSupported("audio/mp4")
            ? "audio/mp4"
            : "";
        const recorder = new MediaRecorder(
          stream,
          mimeType ? { mimeType } : undefined,
        );
        mediaStream.current = stream;
        mediaRecorder.current = recorder;
        mediaChunks.current = [];
        recorder.ondataavailable = (event) => {
          if (event.data.size) mediaChunks.current.push(event.data);
        };
        recorder.onstop = async () => {
          const type = recorder.mimeType || "audio/webm";
          const blob = new Blob(mediaChunks.current, { type });
          stream.getTracks().forEach((track) => track.stop());
          mediaStream.current = null;
          mediaRecorder.current = null;
          setTranscribing(true);
          try {
            const { text } = await transcribeSpeech(
              blob,
              type.includes("mp4") ? "clip.m4a" : "clip.webm",
            );
            if (text.trim()) await dispatch(text.trim());
            else setError("I didn't catch that — try again?");
          } catch (cause) {
            setError(cause instanceof Error ? cause.message : "Could not transcribe");
          } finally {
            setTranscribing(false);
          }
        };
        recorder.start();
        setListening(true);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Microphone unavailable");
      }
      return;
    }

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
    stopSpeech();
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
            {messages.map((message) => {
              const pending = message.role === "assistant" && !message.done && !message.text;
              return (
                <li key={message.id} className={`message message-${message.role}${pending ? " message-pending" : ""}`}>
                  {pending ? (
                    <div className="activity" role="status" aria-live="polite">
                      <span className="typing" aria-hidden="true"><i /><i /><i /></span>
                      {activity && activity.stage !== "thinking" ? (
                        <span className="activity-label">{activity.label}</span>
                      ) : null}
                    </div>
                  ) : (
                    <div className="bubble">
                      <MessageBody text={message.text || "…"} />
                      {message.image ? <ImageCard image={message.image} /> : null}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        )}
        {reminders.map((reminder) => (
          <div key={reminder.id} className="nudge">
            <span className="nudge-label">Reminder</span>
            <span>{reminder.text}</span>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      {error ? <p className="chat-error">{error}</p> : null}

      {pendingApproval ? (
        <div className="inline-approval">
          <span>
            Allow <strong>{pendingApproval.tool}</strong>?
          </span>
          <button
            type="button"
            onClick={() => void decideApproval("approve")}
            disabled={approvalBusy}
          >
            Approve
          </button>
          <button
            type="button"
            className="deny"
            onClick={() => void decideApproval("deny")}
            disabled={approvalBusy}
          >
            Deny
          </button>
        </div>
      ) : null}

      <div className="composer-top">
        <div className="agent-picker">
          <button
            type="button"
            className="agent-chip"
            onClick={() => setPickerOpen((value) => !value)}
            aria-expanded={pickerOpen}
            aria-haspopup="listbox"
            title="Who are you talking to?"
          >
            <span className={`agent-dot agent-${agent}`} aria-hidden="true" />
            {COMPANIONS.find((entry) => entry.id === agent)?.name ?? "Hera"}
            <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="m6 9 6 6 6-6" />
            </svg>
          </button>
          {pickerOpen ? (
            <ul className="agent-menu" role="listbox">
              {COMPANIONS.map((entry) => (
                <li key={entry.id}>
                  <button
                    type="button"
                    role="option"
                    aria-selected={entry.id === agent}
                    className={entry.id === agent ? "agent-option active" : "agent-option"}
                    onClick={() => {
                      onAgent(entry.id);
                      setPickerOpen(false);
                    }}
                  >
                    <span className={`agent-dot agent-${entry.id}`} aria-hidden="true" />
                    <span className="agent-option-text">
                      <strong>{entry.name}</strong>
                      <span className="muted small">{entry.note}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </div>

      {attachment ? (
        <div className="attachment-chip">
          <span>{attachment.name}</span>
          <button type="button" onClick={() => setAttachment(null)} aria-label="Remove attachment">×</button>
        </div>
      ) : null}

      <form className="composer" onSubmit={submit}>
        <input
          ref={fileRef}
          type="file"
          accept=".txt,.md,.csv,.json,.log,.pdf,.docx"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0] ?? null;
            setAttachment(file);
            event.target.value = "";
          }}
        />
        <button
          type="button"
          className="icon-btn"
          onClick={() => fileRef.current?.click()}
          disabled={!ready || uploading}
          aria-label="Attach a document"
          title="Attach a text, PDF or DOCX document"
        >
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="m21.4 11.6-8.9 8.9a6 6 0 0 1-8.5-8.5l9.6-9.6a4 4 0 0 1 5.7 5.7l-9.6 9.6a2 2 0 0 1-2.8-2.8l8.9-8.9" />
          </svg>
        </button>
        <button
          type="button"
          className={`icon-btn live ${live ? "live-on" : ""}`}
          onClick={toggleLive}
          disabled={!asrReady || !ready || !IN_TAURI}
          aria-pressed={live}
          aria-label={live ? "Turn off live listening" : "Listen continuously"}
          title={
            !IN_TAURI
              ? "Continuous live mode is available in the desktop app"
              : asrReady
                ? live
                  ? "Live listening on — just talk"
                  : "Listen continuously"
                : "Microphone unavailable"
          }
        >
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
            <path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4" />
          </svg>
        </button>
        <button
          type="button"
          className={`icon-btn mic ${listening ? "mic-live" : ""} ${transcribing ? "mic-busy" : ""}`}
          onClick={toggleMic}
          disabled={!asrReady || !ready || transcribing || live}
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
            live
              ? "Listening… just talk"
              : listening
                ? "Listening…"
                : uploading
                  ? "Uploading document…"
                  : ready
                    ? "Type a message…"
                    : "Brain not configured"
          }
          disabled={!ready}
          aria-label="Message"
        />
        {generating ? (
          <button type="button" className="send stop" onClick={interruptTurn} aria-label="Stop response" title="Stop response">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
              <rect x="6" y="6" width="12" height="12" rx="2" />
            </svg>
          </button>
        ) : null}
        <button type="submit" className="send" disabled={!ready || uploading || (!text.trim() && !attachment)} aria-label="Send">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 19V5M6 11l6-6 6 6" />
          </svg>
        </button>
      </form>
    </section>
  );
}
