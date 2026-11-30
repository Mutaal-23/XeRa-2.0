import { useCallback, useEffect, useRef, useState } from "react";
import type { AvatarState, GeneratedImage, HeraEvent, Turn } from "./events";

export interface Activity {
  stage: "thinking" | "web_search" | "image_generate" | "tool_run" | "speaking";
  label: string;
}

export interface Timeline {
  connected: boolean;
  state: AvatarState;
  stage: "thinking" | "speaking" | null;
  activity: Activity | null;
  outfitUrl: string | null;
  outfitAgent: string;
  turns: Turn[];
  lastSeq: number;
  emotion: string | null;
  reminders: Array<{ id: number; text: string }>;
  pendingApproval: { id: number; tool: string } | null;
  gesture: { name: string; seq: number; duration_ms?: number } | null;
  cancelledTurns: string[];
  lastError: string | null;
}

const EMPTY: Timeline = {
  connected: false,
  state: "idle",
  stage: null,
  activity: null,
  outfitUrl: null,
  outfitAgent: "hera",
  turns: [],
  lastSeq: 0,
  emotion: null,
  reminders: [],
  pendingApproval: null,
  gesture: null,
  cancelledTurns: [],
  lastError: null,
};

function reduce(timeline: Timeline, event: HeraEvent): Timeline {
  // A late chunk from a cancelled turn must never render.
  if (event.seq <= timeline.lastSeq) return timeline;

  const next: Timeline = { ...timeline, lastSeq: event.seq };
  if (
    event.turn_id &&
    timeline.cancelledTurns.includes(event.turn_id) &&
    event.type !== "speech.interrupted" &&
    event.type !== "turn.ended"
  ) {
    return next;
  }

  switch (event.type) {
    case "avatar.state": {
      const state = event.payload.state as AvatarState | undefined;
      if (state) next.state = state;
      break;
    }
    case "avatar.outfit": {
      const outfitUrl = event.payload.url;
      const outfitAgent = event.payload.agent;
      if (typeof outfitUrl === "string") next.outfitUrl = outfitUrl;
      if (typeof outfitAgent === "string") next.outfitAgent = outfitAgent;
      break;
    }
    case "emotion.changed": {
      const emotion = event.payload.emotion;
      if (typeof emotion === "string") next.emotion = emotion;
      break;
    }
    case "turn.started": {
      if (!event.turn_id) break;
      // The session timeline and the turn stream can both deliver this event;
      // never render the same turn twice.
      if (!timeline.turns.some((turn) => turn.id === event.turn_id)) {
        next.turns = [
          ...timeline.turns,
          { id: event.turn_id, text: "", done: false },
        ];
      }
      // A resumed turn reuses its id, so it is live again.
      if (next.cancelledTurns.includes(event.turn_id)) {
        next.cancelledTurns = next.cancelledTurns.filter((id) => id !== event.turn_id);
      }
      next.activity = { stage: "thinking", label: "Thinking…" };
      next.lastError = null;
      break;
    }
    case "turn.status": {
      const stage = event.payload.stage as Activity["stage"] | undefined;
      const label = String(event.payload.label ?? "");
      if (
        stage === "thinking" ||
        stage === "web_search" ||
        stage === "image_generate" ||
        stage === "tool_run" ||
        stage === "speaking"
      ) {
        next.activity = { stage, label };
      }
      break;
    }
    case "turn.stage": {
      const stage = event.payload.stage;
      if (stage === "thinking" || stage === "speaking") next.stage = stage;
      if (stage === "thinking") next.state = "thinking";
      if (stage === "speaking") next.state = "speaking";
      break;
    }
    case "turn.token": {
      if (!event.turn_id) break;
      // A token that arrives after the turn has ended is a replay or a stray
      // frame: appending it would re-speak words she already said.
      const target = timeline.turns.find((turn) => turn.id === event.turn_id);
      if (target?.done) break;
      const text = String(event.payload.text ?? "");
      if (text) next.activity = null;
      next.turns = timeline.turns.map((turn) =>
        turn.id === event.turn_id ? { ...turn, text: turn.text + text } : turn,
      );
      break;
    }
    case "turn.cleared": {
      if (!event.turn_id) break;
      next.turns = timeline.turns.map((turn) =>
        turn.id === event.turn_id ? { ...turn, text: "", done: false } : turn,
      );
      next.cancelledTurns = next.cancelledTurns.filter((id) => id !== event.turn_id);
      break;
    }
    case "speech.interrupted": {
      if (event.turn_id && !next.cancelledTurns.includes(event.turn_id)) {
        next.cancelledTurns = [...next.cancelledTurns, event.turn_id];
      }
      next.activity = null;
      break;
    }
    case "turn.ended": {
      if (!event.turn_id) break;
      if (event.payload.cancelled === true && !next.cancelledTurns.includes(event.turn_id)) {
        next.cancelledTurns = [...next.cancelledTurns, event.turn_id];
      }
      next.turns = timeline.turns.map((turn) =>
        turn.id === event.turn_id ? { ...turn, done: true } : turn,
      );
      next.stage = null;
      next.activity = null;
      next.state = "idle";
      break;
    }
    case "image.generated": {
      if (!event.turn_id) break;
      const id = String(event.payload.id ?? "");
      const url = String(event.payload.url ?? "");
      if (!id || !url) break;
      const image: GeneratedImage = {
        id,
        url,
        alt: String(event.payload.alt ?? "Generated image"),
        media_type: event.payload.media_type ? String(event.payload.media_type) : undefined,
      };
      next.turns = timeline.turns.map((turn) =>
        turn.id === event.turn_id ? { ...turn, image } : turn,
      );
      break;
    }
    case "gesture.requested": {
      const pose = String(event.payload.pose ?? "idle");
      const duration = Number(event.payload.duration_ms);
      next.gesture = {
        name: pose,
        seq: event.seq,
        ...(Number.isFinite(duration) && duration > 0 ? { duration_ms: duration } : {}),
      };
      break;
    }
    case "tool.ran": {
      if (event.payload.status === "pending") {
        next.pendingApproval = {
          id: Number(event.payload.approval_id),
          tool: String(event.payload.tool ?? "tool"),
        };
      }
      break;
    }
    case "approval.resolved": {
      const id = Number(event.payload.approval_id);
      if (next.pendingApproval?.id === id) next.pendingApproval = null;
      break;
    }
    case "reminder.due": {
      const id = Number(event.payload.id);
      const text = String(event.payload.text ?? "");
      if (text && !timeline.reminders.some((entry) => entry.id === id)) {
        next.reminders = [...timeline.reminders, { id, text }];
      }
      break;
    }
    case "error": {
      // An error ends the turn it belongs to; a turn that never finishes
      // leaves the composer stuck in a generating state.
      const message = String(
        event.payload.message ?? event.payload.detail ?? "The turn failed",
      );
      const turnId = event.turn_id ?? timeline.turns.find((turn) => !turn.done)?.id ?? null;
      if (turnId) {
        next.turns = timeline.turns.map((turn) =>
          turn.id === turnId ? { ...turn, done: true } : turn,
        );
      }
      next.activity = null;
      next.stage = null;
      next.state = "error";
      next.lastError = message;
      break;
    }
    case "session.ended": {
      next.connected = false;
      break;
    }
    default:
      break;
  }

  return next;
}

export function useTimeline(
  sessionId: string | null,
  /** Called when the stream drops, so the caller can tell offline from 401. */
  onStreamError?: () => void,
): Timeline & { ingest: (event: HeraEvent) => void } {
  const [timeline, setTimeline] = useState<Timeline>(EMPTY);
  const sessionRef = useRef<string | null>(sessionId);
  sessionRef.current = sessionId;

  // Events from the turn stream are fed through here too, so the same guard
  // applies to both sources.
  const ingest = useCallback((event: HeraEvent) => {
    const active = sessionRef.current;
    if (!active || event.session_id !== active) return;
    setTimeline((current) => reduce(current, event));
  }, []);

  useEffect(() => {
    // Switching chats must start from a clean transcript: stale turns, a
    // high lastSeq or a cancelled-turn list from the old chat would otherwise
    // leak into the new one.
    setTimeline(sessionId ? { ...EMPTY } : EMPTY);
    if (!sessionId) return;

    const source = new EventSource(
      `/api/v1/sessions/${sessionId}/events`,
    );

    const handle = (message: Event) => {
      const data = (message as MessageEvent<string>).data;
      try {
        const event = JSON.parse(data) as HeraEvent;
        // A frame from a previous chat (or a late connection) is stale.
        if (event.session_id && event.session_id !== sessionId) return;
        setTimeline((current) => reduce(current, event));
      } catch {
        // A malformed frame is a bug; ignore it rather than crash the timeline.
      }
    };

    source.onopen = () => setTimeline((current) => ({ ...current, connected: true }));

    const types: HeraEvent["type"][] = [
      "session.started",
      "session.ended",
      "turn.started",
      "turn.stage",
      "turn.status",
      "turn.token",
      "turn.cleared",
      "turn.ended",
      "avatar.state",
      "avatar.outfit",
      "caption.updated",
      "speech.started",
      "speech.ended",
      "speech.interrupted",
      "emotion.changed",
      "gesture.requested",
      "touch.detected",
      "image.generated",
      "task.updated",
      "approval.requested",
      "approval.resolved",
      "tool.ran",
      "reminder.due",
      "error",
    ];
    for (const type of types) source.addEventListener(type, handle);

    source.onerror = () => {
      setTimeline((current) => ({ ...current, connected: false }));
      // EventSource hides the status code, so the caller verifies the session
      // with a public status probe before treating this as an expiry.
      onStreamError?.();
    };

    return () => {
      source.close();
    };
  }, [sessionId, onStreamError]);

  return { ...timeline, ingest };
}
