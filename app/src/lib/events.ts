export type AvatarState =
  | "idle"
  | "listening"
  | "thinking"
  | "speaking"
  | "interrupted"
  | "working"
  | "error";

export type EventType =
  | "session.started"
  | "session.ended"
  | "turn.started"
  | "turn.stage"
  | "turn.status"
  | "turn.token"
  | "turn.ended"
  | "turn.cleared"
  | "avatar.state"
  | "avatar.outfit"
  | "caption.updated"
  | "speech.started"
  | "speech.audio_chunk"
  | "speech.ended"
  | "speech.interrupted"
  | "emotion.changed"
  | "gesture.requested"
  | "touch.detected"
  | "image.generated"
  | "task.updated"
  | "reminder.due"
  | "nightly.extracted"
  | "approval.requested"
  | "approval.resolved"
  | "tool.ran"
  | "error";

export interface HeraEvent {
  type: EventType;
  session_id: string;
  seq: number;
  ts: string;
  turn_id?: string | null;
  payload: Record<string, unknown>;
}

export interface GeneratedImage {
  id: string;
  url: string;
  alt: string;
  media_type?: string;
}

export interface Turn {
  id: string;
  text: string;
  done: boolean;
  image?: GeneratedImage;
}
