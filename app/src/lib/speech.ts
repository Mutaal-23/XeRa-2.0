import { synthesizeSpeech } from "./api";

/**
 * Shared speech state. The avatar reads `level` every frame to drive the
 * mouth, and `playing` to add talking gestures.
 *
 * Playback uses a plain <audio> element rather than WebAudio: inside the Tauri
 * window (WebKitGTK) an AudioContext can stay suspended with no error, so the
 * sound was synthesized and then silently swallowed. The mouth still follows
 * the real waveform, but the envelope is computed from the WAV bytes and read
 * against the element's currentTime, so no WebAudio node is required.
 */
export const speechState = {
  level: 0,
  playing: false,
  muted: false,
};

interface Job {
  text: string;
  controller: AbortController;
  blob?: Promise<Blob | null>;
}

export function stripStageDirections(text: string): string {
  return text
    .split("\n")
    .filter((line) => !/^\s*(?:\([^()\n]{1,160}\)|\*[^*\n]{1,160}\*)\s*$/.test(line))
    .join("\n")
    .replace(/(?<!\w)\*[^*\n]{1,160}\*(?!\w)/g, "")
    .replace(/^\s*\([^()\n]{1,160}\)\s*/, "")
    .replace(/\s+/g, " ")
    .trim();
}

let queue: Job[] = [];
let pumping = false;
let generation = 0;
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

export function stopSpeech() {
  if (speechState.playing) report("speech_interrupted");
  generation += 1;
  queue.forEach((job) => job.controller.abort());
  queue = [];
  revoke();
}

export function enqueueSpeech(text: string, voice?: string) {
  const body = stripStageDirections(text);
  if (!body || speechState.muted) return;
  const controller = new AbortController();
  queue.push({
    text: body,
    controller,
    blob: synthesizeSpeech(body, voice, controller.signal).catch(() => null),
  });
  if (!pumping) void pump();
}

async function pump() {
  pumping = true;
  const run = generation;
  let announced = false;
  if (queue.length) {
    announced = true;
    report("speech_started");
  }
  while (queue.length) {
    const job = queue.shift();
    if (!job) continue;
    const blob = await job.blob;
    if (run !== generation) break;
    if (!blob) continue;
    await play(blob, run, job.controller);
  }
  pumping = false;
  if (run === generation) {
    if (announced) report("speech_ended");
    revoke();
  }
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

  try {
    await element.play();
  } catch {
    // A blocked autoplay must not wedge the queue: drop this chunk.
    if (audio === element) revoke();
    URL.revokeObjectURL(url);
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
  URL.revokeObjectURL(url);
}

/** Speak a complete line in one go, bypassing the sentence stream. */
export function speak(text: string) {
  enqueueSpeech(text);
}

export function setMuted(muted: boolean) {
  speechState.muted = muted;
  if (muted) stopSpeech();
}
