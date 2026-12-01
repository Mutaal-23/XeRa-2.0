import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type FormEvent,
  type RefObject,
} from "react";
import {
  cancelListening,
  cancelTurn,
  getApprovals,
  getHistory,
  liveEventsUrl,
  liveMuteUrl,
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
import { currentActivity, looksLikeOwnSpeech, onSpeechActivity, speechQuietFor, stopSpeech } from "../lib/speech";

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

const CACHE_LIMIT = 200;

/** How long capture stays muted after her queue drains, before release. */
const SPEECH_TAIL_MS = 700;
/** Transcripts arriving this soon after she stops are still her own tail. */
const ECHO_GUARD_MS = 800;
/** The same utterance re-detected by the server's VAD is one utterance. */
const HEARING_REPEAT_MS = 10_000;

function messagesKey(sessionId: string): string {
  return `xera-messages:${sessionId}`;
}

function draftKey(sessionId: string): string {
  return `xera-draft:${sessionId}`;
}

function readMessages(sessionId: string): Msg[] {
  try {
    const raw = localStorage.getItem(messagesKey(sessionId));
    if (!raw) return [];
    const parsed = JSON.parse(raw) as Msg[];
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((message) => message && typeof message.id === "string");
  } catch {
    return [];
  }
}

interface Props {
  session: SessionInfo | null;
  agent: Companion;
  onAgent: (agent: Companion) => void;
  onChats: () => void;
  chatsButtonRef?: RefObject<HTMLButtonElement | null>;
  turns: Turn[];
  activity: Activity | null;
  ready: boolean;
  offline: boolean;
  reminders: Array<{ id: number; text: string }>;
  pendingApproval: { id: number; tool: string } | null;
  asrReady: boolean;
  onTitle: (title: string) => void;
  onEvent: (event: HeraEvent) => void;
  onListeningChange: (listening: boolean) => void;
}

/** What a sibling panel (Tools & approvals) may ask the chat to do. */
export interface ChatHandle {
  /** Stream the server's `/approvals/{id}/resume` turn into the transcript. */
  resumeApproval: (id: number) => Promise<void>;
  /** True while a turn stream owns the chat (resolving then would strand it). */
  isBusy: () => boolean;
  /** Emergency stop: cancel turns, speech and live listening. */
  killSwitch: () => Promise<void>;
}

export const ChatPanel = forwardRef<ChatHandle, Props>(function ChatPanel(
  {
    session,
    agent,
    onAgent,
    onChats,
    chatsButtonRef,
    turns,
    activity,
    ready,
    offline,
    reminders,
    pendingApproval,
    asrReady,
    onTitle,
    onEvent,
    onListeningChange,
  }: Props,
  ref,
) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [attachment, setAttachment] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryText, setRetryText] = useState<string | null>(null);
  const [recoveredApproval, setRecoveredApproval] = useState<{ id: number; tool: string } | null>(null);
  const [listening, setListening] = useState(false);
  const [live, setLive] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [stoppedTurns, setStoppedTurns] = useState<Set<string>>(() => new Set());
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const listeningRef = useRef(false);
  const sessionId = session?.session_id ?? null;
  // A turn that was stopped locally must not keep the composer in generating
  // state while the server's end-of-turn event catches up (or never arrives).
  const generating = turns.some((turn) => !turn.done && !stoppedTurns.has(turn.id));
  const liveSource = useRef<EventSource | null>(null);
  const liveQueue = useRef<string[]>([]);
  const queueRunning = useRef(false);
  const turnController = useRef<AbortController | null>(null);
  const activeTurn = useRef<string | null>(null);
  const lastAgent = useRef(agent);
  const mediaRecorder = useRef<MediaRecorder | null>(null);
  const mediaStream = useRef<MediaStream | null>(null);
  const mediaChunks = useRef<Blob[]>([]);
  const agentButtonRef = useRef<HTMLButtonElement | null>(null);
  const lastHeard = useRef<{ text: string; at: number } | null>(null);

  // Restore the stored transcript so a reload or an old chat is not empty, and
  // fall back to the local cache when the service is unreachable.
  useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;
    const cached = readMessages(sessionId);
    setMessages(cached);
    setRecoveredApproval(null);
    try {
      setText(localStorage.getItem(draftKey(sessionId)) ?? "");
    } catch {
      // Storage can be disabled; the composer still works.
      setText("");
    }
    // Offline: the cached transcript above is all we have; retry the server
    // copy when the connection comes back.
    if (offline) return;
    void getHistory(sessionId, "web")
      .then(({ messages }) => {
        if (cancelled) return;
        const restored = messages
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
        setMessages((prev) => {
          const restoredIds = new Set(restored.map((message) => message.id));
          // Keep only optimistic/live entries that the server has not already
          // persisted. Completed cached turn bubbles are replaced by the
          // authoritative stored transcript.
          const pending = prev.filter((message) => {
            if (restoredIds.has(message.id)) return false;
            if (!message.done) return true;
            if (!message.id.startsWith("u-") || message.role !== "user") return false;
            return !restored.some(
              (stored) => stored.role === "user" && stored.text === message.text,
            );
          });
          return [...restored, ...pending];
        });
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [sessionId, offline]);

  // A local copy means a reload while the service is down still shows the
  // conversation that just happened.
  useEffect(() => {
    if (!sessionId || messages.length === 0) return;
    try {
      const compact = messages.slice(-CACHE_LIMIT).map((message) => ({
        ...message,
        text: message.text.slice(0, 8000),
      }));
      localStorage.setItem(messagesKey(sessionId), JSON.stringify(compact));
    } catch {
      // Quota or private mode: caching is best effort.
    }
  }, [messages, sessionId]);

  // Pending approvals survive a reload on the server; reconstruct the prompt
  // so it can still be decided from the chat.
  useEffect(() => {
    if (!sessionId || offline) return;
    let cancelled = false;
    void getApprovals()
      .then(({ approvals }) => {
        if (cancelled) return;
        const pending = approvals.filter(
          (approval) =>
            approval.status === "pending" &&
            approval.session_id === sessionId &&
            (!approval.expires_at || new Date(approval.expires_at).getTime() > Date.now()),
        );
        if (pending.length) setRecoveredApproval({ id: pending[0].id, tool: pending[0].tool });
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [sessionId, offline]);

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

  // Live mode: her own voice must never be transcribed back. Capture is muted
  // the moment a sentence is queued — before synthesis, so before the first
  // sample plays — and stays muted through the whole queue and the gaps between
  // sentences, releasing only after a short tail. A clip ending is not the end
  // of speech: the next sentence may still be rendering.
  useEffect(() => {
    if (!live) return;
    let tail: number | null = null;
    // Start from the real state instead of assuming silence: if she is already
    // mid-sentence, capture is muted before the first request lands.
    let muted = currentActivity().active;
    void muteLive(muted).catch(() => undefined);
    const want = (next: boolean) => {
      if (muted === next) return;
      muted = next;
      void muteLive(next).catch(() => undefined);
    };
    const clearTail = () => {
      if (tail !== null) window.clearTimeout(tail);
      tail = null;
    };
    const off = onSpeechActivity(({ active }) => {
      if (active) {
        clearTail();
        want(true);
        return;
      }
      if (!muted) return;
      clearTail();
      tail = window.setTimeout(() => {
        tail = null;
        want(false);
      }, SPEECH_TAIL_MS);
    });
    // A dropped mute request would leave the microphone deaf for the rest of
    // the session; re-assert the desired state cheaply.
    const reconcile = window.setInterval(() => {
      void muteLive(muted).catch(() => undefined);
    }, 4_000);
    // Closing or reloading the tab must hand the microphone back. sendBeacon
    // survives teardown where a normal fetch would be cancelled.
    const handBack = () => {
      try {
        const body = new Blob([JSON.stringify({ muted: false })], {
          type: "application/json",
        });
        if (navigator.sendBeacon(liveMuteUrl, body)) {
          muted = false;
        } else {
          want(false);
        }
      } catch {
        want(false);
      }
    };
    window.addEventListener("pagehide", handBack);
    return () => {
      off();
      clearTail();
      window.clearInterval(reconcile);
      window.removeEventListener("pagehide", handBack);
      void muteLive(false).catch(() => undefined);
    };
  }, [live]);

  // Leaving the panel must never leave the microphone or a turn running.
  useEffect(
    () => () => {
      const turnId = activeTurn.current;
      const controller = turnController.current;
      turnController.current = null;
      activeTurn.current = null;
      controller?.abort();
      if (turnId) void cancelTurn(turnId).catch(() => undefined);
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

  // Switching companion mid-answer abandons the old turn instead of letting
  // it finish under the other agent's name.
  useEffect(() => {
    if (lastAgent.current === agent) return;
    lastAgent.current = agent;
    abortTurn();
  }, [agent]);

  // Escape closes the agent menu and puts focus back on the chip that opened
  // it, so a keyboard user is never dropped on <body>.
  useEffect(() => {
    if (!pickerOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      setPickerOpen(false);
      agentButtonRef.current?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pickerOpen]);

  useImperativeHandle(ref, () => ({
    resumeApproval: resumeTurn,
    isBusy: () => turnController.current !== null,
    killSwitch,
  }));

  /** Feed a turn-stream event into the shared timeline and track its id. */
  function trackEvent(event: HeraEvent) {
    if (event.turn_id && (event.type === "turn.started" || event.type === "turn.cleared")) {
      const turnId = event.turn_id;
      activeTurn.current = turnId;
      // A resumed turn reuses its id; it is live again.
      setStoppedTurns((prev) => {
        if (!prev.has(turnId)) return prev;
        const next = new Set(prev);
        next.delete(turnId);
        return next;
      });
    }
    if (event.type === "turn.ended") activeTurn.current = null;
    onEvent(event);
  }

  function markTurnStopped(turnId: string | null) {
    if (!turnId) return;
    setStoppedTurns((prev) => {
      if (prev.has(turnId)) return prev;
      const next = new Set(prev);
      next.add(turnId);
      return next;
    });
  }

  async function dispatch(value: string, echo = true) {
    const body = value.trim();
    if (!body || !session || !ready) return;
    // One turn at a time: a second send while a stream is open would
    // interleave two answers and give Stop an ambiguous target.
    if (turnController.current) return;

    stopSpeech();
    setError(null);
    setRetryText(null);
    if (echo) {
      setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", text: body }]);
      onTitle(body.slice(0, 48));
    }
    if (sessionId) {
      try {
        localStorage.removeItem(draftKey(sessionId));
      } catch {
        // Storage can be unavailable.
      }
    }
    const controller = new AbortController();
    turnController.current = controller;
    let lastTurnId: string | null = null;
    let ended = false;

    try {
      await sendTurn(
        session.session_id,
        body,
        { agent },
        (event) => {
          if (event.type === "turn.started" && event.turn_id) lastTurnId = event.turn_id;
          if (event.type === "turn.ended") ended = true;
          trackEvent(event);
        },
        controller.signal,
      );
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === "AbortError")) {
        setError(cause instanceof Error ? cause.message : "Send failed");
        setRetryText(body);
      }
    } finally {
      if (turnController.current === controller) {
        // A stream that ended without a terminal event must not leave the
        // composer generating forever.
        if (!ended) markTurnStopped(lastTurnId);
        turnController.current = null;
        activeTurn.current = null;
      }
    }
  }

  function abortTurn() {
    const turnId = activeTurn.current;
    const controller = turnController.current;
    turnController.current = null;
    activeTurn.current = null;
    controller?.abort();
    if (turnId) {
      markTurnStopped(turnId);
      void cancelTurn(turnId).catch(() => undefined);
    }
  }

  function interruptTurn() {
    stopSpeech();
    abortTurn();
  }

  /**
   * Emergency stop: cancel every live turn, silence speech, close live
   * listening and hand the microphone back. Safe to call when nothing runs.
   */
  async function killSwitch() {
    stopSpeech();
    const turnId = activeTurn.current;
    const controller = turnController.current;
    turnController.current = null;
    activeTurn.current = null;
    controller?.abort();

    const ids = new Set<string>();
    if (turnId) ids.add(turnId);
    for (const turn of turns) if (!turn.done) ids.add(turn.id);
    for (const id of ids) {
      markTurnStopped(id);
      void cancelTurn(id).catch(() => undefined);
    }

    liveQueue.current = [];
    if (liveSource.current) {
      liveSource.current.close();
      liveSource.current = null;
    }
    setLive(false);

    if (listeningRef.current) {
      listeningRef.current = false;
      setListening(false);
      void cancelListening().catch(() => undefined);
    }
    const recorder = mediaRecorder.current;
    if (recorder) {
      // Never let an emergency stop transcribe and send the clip it cuts off.
      recorder.onstop = null;
      if (recorder.state !== "inactive") recorder.stop();
    }
    mediaChunks.current = [];
    mediaStream.current?.getTracks().forEach((track) => track.stop());
    mediaStream.current = null;
    mediaRecorder.current = null;

    await stopLive().catch(() => undefined);
    stopSpeech();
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
        if (event.type !== "text" || !event.text?.trim()) return;
        const heard = event.text.trim();
        // The service can finish transcribing an utterance that started before
        // the mute landed, and a speaker's tail can still reach the mic. Never
        // answer her own voice: drop anything heard while she is still talking,
        // right after she stops, or that repeats what she just said.
        if (!speechQuietFor(ECHO_GUARD_MS)) return;
        if (looksLikeOwnSpeech(heard)) return;
        // The server's VAD can hand the same utterance over twice; one
        // utterance is one turn.
        const key = heard.toLowerCase().replace(/\s+/g, " ");
        const previous = lastHeard.current;
        if (previous && previous.text === key && Date.now() - previous.at < HEARING_REPEAT_MS) {
          return;
        }
        lastHeard.current = { text: key, at: Date.now() };
        void enqueueTurn(heard);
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
    const target = pendingApproval ?? recoveredApproval;
    if (!target || approvalBusy) return;
    if (turnController.current) {
      setError("Wait for the current reply to finish first.");
      return;
    }
    setApprovalBusy(true);
    setError(null);
    try {
      const result = await resolveApproval(target.id, decision);
      setRecoveredApproval(null);
      if (result.status === "expired") {
        setError("That approval has expired.");
      } else if (decision === "approve") {
        // Denying only records the decision; resuming is an approval action.
        await resumeTurn(target.id);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Approval failed");
    } finally {
      setApprovalBusy(false);
    }
  }

  async function resumeTurn(id: number) {
    // One stream at a time; a second would interleave two answers.
    if (turnController.current) {
      setError("Wait for the current reply to finish first.");
      return;
    }
    setRecoveredApproval((current) => (current && current.id === id ? null : current));
    const controller = new AbortController();
    turnController.current = controller;
    let lastTurnId: string | null = null;
    let ended = false;
    try {
      await resumeApproval(
        id,
        (event) => {
          if (event.turn_id && (event.type === "turn.started" || event.type === "turn.cleared")) {
            lastTurnId = event.turn_id;
          }
          if (event.type === "turn.ended") ended = true;
          trackEvent(event);
        },
        controller.signal,
      );
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === "AbortError")) {
        setError(cause instanceof Error ? cause.message : "Approval failed");
      }
    } finally {
      if (turnController.current === controller) {
        if (!ended) markTurnStopped(lastTurnId);
        turnController.current = null;
        activeTurn.current = null;
      }
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const value = text.trim();
    if ((!value && !attachment) || !ready || uploading || generating || turnController.current) return;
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

      {error ? (
        <p className="chat-error">
          <span>{error}</span>
          {retryText ? (
            <button
              type="button"
              className="ghost-btn"
              onClick={() => {
                setError(null);
                void dispatch(retryText, false);
              }}
            >
              Retry
            </button>
          ) : null}
        </p>
      ) : null}

      {pendingApproval ?? recoveredApproval ? (
        <div className="inline-approval">
          <span>
            Allow <strong>{(pendingApproval ?? recoveredApproval)!.tool}</strong>?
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
        <button
          type="button"
          ref={chatsButtonRef}
          className="chats-toggle"
          onClick={onChats}
          aria-label="Chat history"
          title="Chat history"
        >
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M4 6h16M4 12h16M4 18h10" />
          </svg>
          Chats
        </button>
        <div className="agent-picker">
          <button
            type="button"
            ref={agentButtonRef}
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
                      agentButtonRef.current?.focus();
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
          onChange={(event) => {
            const value = event.target.value;
            setText(value);
            if (!sessionId) return;
            try {
              if (value) localStorage.setItem(draftKey(sessionId), value);
              else localStorage.removeItem(draftKey(sessionId));
            } catch {
              // Storage can be unavailable.
            }
          }}
          placeholder={
            live
              ? "Listening… just talk"
              : listening
                ? "Listening…"
                : uploading
                  ? "Uploading document…"
                  : offline
                    ? "Offline — service unreachable"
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
        <button type="submit" className="send" disabled={!ready || uploading || generating || (!text.trim() && !attachment)} aria-label="Send">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 19V5M6 11l6-6 6 6" />
          </svg>
        </button>
      </form>
    </section>
  );
});
