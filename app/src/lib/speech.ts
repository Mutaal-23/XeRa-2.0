import { synthesizeSpeech } from "./api";

/**
 * Shared speech state. The avatar reads `level` every frame to drive the
 * mouth, and `playing` to add talking gestures. Nothing here touches React
 * state, so a 60fps audio loop never re-renders the tree.
 *
 * Speech is queued sentence by sentence: each new sentence starts synthesizing
 * while the previous one is still playing, so she begins talking on the first
 * finished sentence instead of waiting for the whole reply.
 */
export const speechState = {
  level: 0,
  playing: false,
  muted: false,
};

let context: AudioContext | null = null;
let source: AudioBufferSourceNode | null = null;
let analyser: AnalyserNode | null = null;
let samples: Uint8Array<ArrayBuffer> | null = null;
let frame = 0;

/** Bumped on every stop so in-flight synthesis results are discarded. */
let generation = 0;
let queue: Array<Promise<Blob | null>> = [];
let pumping = false;

function ensureContext(): AudioContext {
  if (!context) {
    context = new AudioContext();
    document.addEventListener(
      "pointerdown",
      () => {
        void context?.resume();
      },
      { once: true },
    );
  }
  if (context.state === "suspended") void context.resume();
  return context;
}

function stopSource() {
  if (source) {
    try {
      source.stop();
    } catch {
      // already stopped
    }
    source.disconnect();
    source = null;
  }
  analyser = null;
  samples = null;
  cancelAnimationFrame(frame);
}

function quiet() {
  stopSource();
  speechState.playing = false;
  speechState.level = 0;
}

export function stopSpeech() {
  generation += 1;
  queue = [];
  quiet();
}

/** Queue one sentence (or any short chunk) for playback. */
export function enqueueSpeech(text: string) {
  const body = text.trim();
  if (!body || speechState.muted) return;
  queue.push(synthesizeSpeech(body).catch(() => null));
  if (!pumping) void pump();
}

async function pump() {
  pumping = true;
  const run = generation;
  while (queue.length) {
    const pending = queue.shift();
    if (!pending) continue;
    const blob = await pending;
    if (run !== generation) break;
    if (!blob) continue;
    await play(blob, run);
  }
  pumping = false;
  if (run === generation) quiet();
}

async function play(blob: Blob, run: number) {
  const ctx = ensureContext();
  let audio: AudioBuffer;
  try {
    audio = await ctx.decodeAudioData(await blob.arrayBuffer());
  } catch {
    return;
  }
  if (run !== generation) return;

  const src = ctx.createBufferSource();
  src.buffer = audio;
  const node = ctx.createAnalyser();
  node.fftSize = 256;
  src.connect(node);
  node.connect(ctx.destination);

  source = src;
  analyser = node;
  samples = new Uint8Array(node.fftSize);
  speechState.playing = true;

  await new Promise<void>((resolve) => {
    src.onended = () => {
      if (source === src) {
        quiet();
      }
      resolve();
    };
    src.start();
    const tick = () => {
      if (run !== generation || !analyser || !samples) return;
      analyser.getByteTimeDomainData(samples);
      let sum = 0;
      for (let i = 0; i < samples.length; i += 1) {
        const v = (samples[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / samples.length);
      speechState.level = Math.min(1, rms * 3.2);
      frame = requestAnimationFrame(tick);
    };
    tick();
  });
}

/** Speak a complete line in one go, bypassing the sentence stream. */
export function speak(text: string) {
  enqueueSpeech(text);
}

export function setMuted(muted: boolean) {
  speechState.muted = muted;
  if (muted) stopSpeech();
}
