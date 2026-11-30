import { synthesizeSpeech } from "./api";
import { isOwnSpeech, normalizeSpeech, stripStageDirections, type SpokenLine } from "./spokenText";

export { sentenceEnd, stripStageDirections } from "./spokenText";

/**
 * Shared speech state. The avatar reads `level` every frame to drive the
 * mouth, and `playing` to add talking gestures.
 *
 * Playback uses a plain <audio> element rather than WebAudio: inside the Tauri
 * window (WebKitGTK) an AudioContext can stay suspended with no error, so the
 * sound was synthesized and then silently swallowed. The mouth still follows
 * the real waveform, but the envelope is computed from the WAV bytes and read
 * against the element's currentTime, so no WebAudio node is required.
 *
 * This module is the *only* playback path. Every trigger (streamed sentences,
 * reminders, poke reactions, voice previews) goes through `enqueueSpeech` or
 * `playClip`, so one queue, one element and one owner exist per document.
 * Whether this document may speak at all is decided by the playback lease
 * (`playbackLease.ts`) plus the window it is running in, and pushed here with
 * `setSpeechEnabled`.
 */
export const speechState = {
  level: 0,
  playing: false,
  muted: false,
  /**
   * False in the floating avatar window, in the avatar-only view, and in every
   * tab that lost the single-speaker lease. Queued audio is dropped and no new
   * audio starts while this is false.
   */
  enabled: true,
};

interface Job {
  controller: AbortController;
  blob?: Promise<Blob | null>;
}

/** One queue entry state that consumers (live mute, tests) can observe. */
export interface SpeechActivity {
  active: boolean;
  playing: boolean;
  queued: number;
}

let queue: Job[] = [];
let pumping = false;
/** A job taken off the queue that is still rendering or starting to play. */
let inFlight = false;
let generation = 0;
/** Generation that has already reported `speech_started`, if any. */
let announcedRun = -1;
let source: "turn" | "preview" = "turn";
let reporter: ((fact: "speech_started" | "speech_ended" | "speech_interrupted") => void) | null = null;

export function setSpeechReporter(next: typeof reporter) {
  reporter = next;
}

function report(fact: "speech_started" | "speech_ended" | "speech_interrupted") {
  try {
    reporter?.(fact);
  } catch {
    // Behavior reporting is best-effort and must never block speech.
  }
}

let audio: HTMLAudioElement | null = null;
let activeController: AbortController | null = null;
let settlePlayback: (() => void) | null = null;
let envelope: Float32Array | null = null;
let frame = 0;
let lastMirrorAt = 0;

// -- activity fan-out ------------------------------------------------------

const activityListeners = new Set<(activity: SpeechActivity) => void>();
/** Timestamp of the last activity transition, used to ignore her own echo. */
let lastTransitionAt = 0;

export function currentActivity(): SpeechActivity {
  return {
    // A job that has left the queue but is still rendering counts as speech:
    // the gap between two sentences is not an invitation for the microphone.
    active: speechState.playing || inFlight || queue.length > 0,
    playing: speechState.playing,
    queued: queue.length + (inFlight ? 1 : 0),
  };
}

/**
 * Subscribe to "is she speaking right now" for the whole queue, not just one
 * clip. Live microphone capture mutes on the first job — before synthesis, so
 * before the first sample plays — and unmutes only after the queue drains.
 */
export function onSpeechActivity(listener: (activity: SpeechActivity) => void): () => void {
  activityListeners.add(listener);
  try {
    listener(currentActivity());
  } catch {
    // A listener must not break speech.
  }
  return () => {
    activityListeners.delete(listener);
  };
}

function emitActivity() {
  lastTransitionAt = Date.now();
  const activity = currentActivity();
  broadcastPlayback();
  for (const listener of activityListeners) {
    try {
      listener(activity);
    } catch {
      // Keep notifying the others.
    }
  }
}

// -- cross-document mirror -------------------------------------------------
//
// Only the owner renders audio, but the floating avatar window and any extra
// chat tab still have to *look* like they are talking, and a tab that is
// running live capture has to know when she is really speaking. The owner
// broadcasts its playback state; followers mirror it and give up on it quickly
// if the owner disappears (closed, crashed or demoted).

const MIRROR_CHANNEL = "xera-speech-playback";
const MIRROR_TIMEOUT_MS = 1_500;
const MIRROR_SEND_MS = 100;

const playbackChannel =
  typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(MIRROR_CHANNEL);
let mirroredAt = 0;
let mirrorWatchdog = 0;

function broadcastPlayback() {
  // Followers never speak, so they never publish a playback state.
  if (!playbackChannel || !speechState.enabled) return;
  try {
    playbackChannel.postMessage({
      playing: speechState.playing,
      level: speechState.level,
      at: Date.now(),
    });
  } catch {
    // A closed channel is not an error worth surfacing.
  }
}

function clearMirror() {
  window.clearInterval(mirrorWatchdog);
  mirrorWatchdog = 0;
  if (!speechState.playing && speechState.level === 0) return;
  speechState.playing = false;
  speechState.level = 0;
  emitActivity();
}

function armMirrorWatchdog() {
  if (mirrorWatchdog) return;
  mirrorWatchdog = window.setInterval(() => {
    if (Date.now() - mirroredAt < MIRROR_TIMEOUT_MS) return;
    clearMirror();
  }, 500);
}

if (playbackChannel) {
  playbackChannel.onmessage = (message: MessageEvent) => {
    const data = message.data as { playing?: unknown; level?: unknown } | null;
    if (speechState.enabled || typeof data?.playing !== "boolean") return;
    mirroredAt = Date.now();
    speechState.playing = data.playing;
    speechState.level =
      typeof data.level === "number" ? Math.min(1, Math.max(0, data.level)) : 0;
    emitActivity();
    if (speechState.playing) armMirrorWatchdog();
  };
}

// -- own-voice recognition -------------------------------------------------

const RECENT_SPOKEN_LIMIT = 8;
const recentSpoken: SpokenLine[] = [];

function rememberSpoken(text: string) {
  const body = normalizeSpeech(text);
  if (!body) return;
  recentSpoken.push({ text: body, at: Date.now() });
  if (recentSpoken.length > RECENT_SPOKEN_LIMIT) recentSpoken.shift();
}

/** True when a transcript is (most likely) her own voice coming back. */
export function looksLikeOwnSpeech(text: string, windowMs = 8_000): boolean {
  return isOwnSpeech(text, recentSpoken, Date.now(), windowMs);
}

/** True when nothing has been spoken or queued for `ms` milliseconds. */
export function speechQuietFor(ms: number): boolean {
  if (currentActivity().active) return false;
  return Date.now() - lastTransitionAt >= ms;
}

// -- playback --------------------------------------------------------------

function revoke() {
  settlePlayback?.();
  settlePlayback = null;
  activeController?.abort();
  activeController = null;
  if (audio) {
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    audio = null;
  }
  cancelAnimationFrame(frame);
  envelope = null;
  speechState.playing = false;
  speechState.level = 0;
}

/** Stop everything: the queue, the clip on the air and its object URL. */
export function stopSpeech() {
  if (speechState.playing) report("speech_interrupted");
  generation += 1;
  announcedRun = -1;
  const jobs = queue;
  queue = [];
  for (const job of jobs) job.controller.abort();
  revoke();
  emitActivity();
}

/** Disable or enable speech for this document (window role, lease, view). */
export function setSpeechEnabled(enabled: boolean) {
  if (speechState.enabled === enabled) return;
  // Stop and publish the stop while this document is still allowed to speak,
  // so followers drop the mirrored "talking" state immediately.
  if (!enabled) stopSpeech();
  speechState.enabled = enabled;
  // Taking over from a previous owner: do not inherit its last mirrored level.
  if (enabled) clearMirror();
}

export function enqueueSpeech(text: string, voice?: string): boolean {
  if (!speechState.enabled || speechState.muted) return false;
  const body = stripStageDirections(text);
  if (!body) return false;
  const controller = new AbortController();
  source = "turn";
  queue.push({
    controller,
    blob: synthesizeSpeech(body, voice, controller.signal).catch(() => null),
  });
  rememberSpoken(body);
  emitActivity();
  void pump();
  return true;
}

/** Queue an already-rendered clip (voice preview) on the same single path. */
export function playClip(blob: Blob): boolean {
  if (!speechState.enabled || speechState.muted) return false;
  // A preview owns the speakers: cancelling the sentence queue beats layering
  // two voices on top of each other.
  stopSpeech();
  const controller = new AbortController();
  source = "preview";
  queue.push({ controller, blob: Promise.resolve(blob) });
  emitActivity();
  void pump();
  return true;
}

/** True while a preview clip (not a spoken answer) owns the audio element. */
export function isPreviewActive(): boolean {
  return source === "preview" && currentActivity().active;
}

async function pump() {
  if (pumping) return;
  pumping = true;
  try {
    while (queue.length) {
      const job = queue.shift();
      if (!job) continue;
      inFlight = true;
      emitActivity();
      try {
        const run = generation;
        const blob = await job.blob;
        // Stop, a new owner, or a preview landed while this job was rendering:
        // the job is stale and the new pump (if any) owns the queue.
        if (run !== generation) continue;
        if (!blob) continue;
        if (announcedRun !== run) {
          announcedRun = run;
          report("speech_started");
        }
        await play(blob, run, job.controller);
        // Playback was interrupted by a stop or a new owner: the queue was
        // replaced, so look again instead of abandoning what arrived after.
        if (run !== generation) continue;
      } finally {
        inFlight = false;
      }
    }
  } finally {
    pumping = false;
  }
  if (announcedRun === generation) {
    announcedRun = -1;
    report("speech_ended");
  }
  if (queue.length === 0 && !speechState.playing) revoke();
  emitActivity();
}

/** RMS envelope at ~20ms resolution, straight from the PCM samples. */
function envelopeOf(buffer: ArrayBuffer): { envelope: Float32Array; duration: number } | null {
  const view = new DataView(buffer);
  if (view.byteLength < 44) return null;

  let rate = 22050;
  let offset = 12;
  let dataStart = -1;
  let dataLength = 0;

  while (offset + 8 <= view.byteLength) {
    const id = String.fromCharCode(
      view.getUint8(offset),
      view.getUint8(offset + 1),
      view.getUint8(offset + 2),
      view.getUint8(offset + 3),
    );
    const size = view.getUint32(offset + 4, true);
    if (id === "fmt ") rate = view.getUint32(offset + 12, true) || rate;
    if (id === "data") {
      dataStart = offset + 8;
      dataLength = Math.min(size, view.byteLength - dataStart);
      break;
    }
    offset += 8 + size + (size % 2);
  }
  if (dataStart < 0 || dataLength < 2) return null;

  const samples = Math.floor(dataLength / 2);
  const window = Math.max(1, Math.round(rate * 0.02));
  const buckets = Math.max(1, Math.ceil(samples / window));
  const envelope = new Float32Array(buckets);
  for (let b = 0; b < buckets; b += 1) {
    const from = b * window;
    const to = Math.min(samples, from + window);
    let sum = 0;
    for (let i = from; i < to; i += 1) {
      const v = view.getInt16(dataStart + i * 2, true) / 32768;
      sum += v * v;
    }
    envelope[b] = Math.sqrt(sum / Math.max(1, to - from));
  }
  return { envelope, duration: samples / rate };
}

async function play(blob: Blob, run: number, controller: AbortController) {
  let buffer: ArrayBuffer;
  try {
    buffer = await blob.arrayBuffer();
  } catch {
    return;
  }
  const shaped = envelopeOf(buffer);
  if (run !== generation) return;

  const url = URL.createObjectURL(new Blob([buffer], { type: "audio/wav" }));
  const element = new Audio(url);
  element.preload = "auto";
  audio = element;
  activeController = controller;
  envelope = shaped?.envelope ?? null;
  speechState.playing = true;
  emitActivity();

  try {
    await element.play();
  } catch {
    // A blocked autoplay must not wedge the queue: drop this chunk.
    if (audio === element) revoke();
    URL.revokeObjectURL(url);
    emitActivity();
    return;
  }

  await new Promise<void>((resolve) => {
    const finish = () => {
      resolve();
    };
    settlePlayback = finish;
    element.onended = finish;
    element.onerror = finish;

    const tick = () => {
      if (run !== generation || audio !== element) return;
      if (envelope && shaped) {
        const index = Math.floor((element.currentTime / shaped.duration) * envelope.length);
        speechState.level = Math.min(1, (envelope[Math.max(0, index)] ?? 0) * 3.4);
      }
      const now = Date.now();
      if (now - lastMirrorAt >= MIRROR_SEND_MS) {
        lastMirrorAt = now;
        broadcastPlayback();
      }
      frame = requestAnimationFrame(tick);
    };
    tick();
  });

  settlePlayback = null;
  if (activeController === controller) activeController = null;
  if (audio === element) {
    audio = null;
    speechState.playing = false;
    speechState.level = 0;
  }
  // Drop the media element's hold on the decoded clip, then the URL itself.
  element.removeAttribute("src");
  element.load();
  URL.revokeObjectURL(url);
  emitActivity();
}

/** Speak a complete line in one go, bypassing the sentence stream. */
export function speak(text: string) {
  enqueueSpeech(text);
}

export function setMuted(muted: boolean) {
  if (speechState.muted === muted) {
    if (muted) stopSpeech();
    return;
  }
  speechState.muted = muted;
  if (muted) stopSpeech();
}
