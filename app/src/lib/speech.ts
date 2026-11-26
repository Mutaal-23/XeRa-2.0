import { synthesizeSpeech } from "./api";

/**
 * Shared speech state. The avatar reads `level` every frame to drive the
 * mouth, and `playing` to add talking gestures. Nothing here touches React
 * state, so a 60fps audio loop never re-renders the tree.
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

function stop() {
  if (source) {
    try {
      source.stop();
    } catch {
      // already stopped
    }
    source.disconnect();
    source = null;
  }
  cancelAnimationFrame(frame);
  speechState.playing = false;
  speechState.level = 0;
}

export function stopSpeech() {
  stop();
}

export async function speak(text: string) {
  const body = text.trim();
  if (!body || speechState.muted) return;

  stop();
  let blob: Blob;
  try {
    blob = await synthesizeSpeech(body);
  } catch {
    return;
  }

  const ctx = ensureContext();
  let audio: AudioBuffer;
  try {
    audio = await ctx.decodeAudioData(await blob.arrayBuffer());
  } catch {
    return;
  }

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

  src.onended = () => {
    if (source === src) stop();
  };
  src.start();

  const tick = () => {
    if (!analyser || !samples) return;
    analyser.getByteTimeDomainData(samples);
    let sum = 0;
    for (let i = 0; i < samples.length; i += 1) {
      const v = (samples[i] - 128) / 128;
      sum += v * v;
    }
    const rms = Math.sqrt(sum / samples.length);
    speechState.level = Math.min(1, rms * 3.2);
    if (speechState.playing) frame = requestAnimationFrame(tick);
  };
  tick();
}

export function setMuted(muted: boolean) {
  speechState.muted = muted;
  if (muted) stop();
}
