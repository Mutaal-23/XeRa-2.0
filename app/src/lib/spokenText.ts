/**
 * Pure text rules used by speech playback.
 *
 * Kept separate from `speech.ts` so the sentence splitter and the own-voice
 * detector can be tested without a DOM, an audio element or a network.
 */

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

/**
 * Index just past the first finished sentence, or -1 while more text is
 * needed. "Finished" means a run of `.`/`!`/`?`/`…` followed by whitespace, so
 * "3.5" and "e.g." do not split and a sentence that ends the current buffer
 * waits for the next token.
 */
export function sentenceEnd(text: string): number {
  const marks = ".!?…";
  for (let i = 0; i < text.length; i += 1) {
    if (!marks.includes(text[i])) continue;
    let j = i;
    while (j + 1 < text.length && marks.includes(text[j + 1])) j += 1;
    if (j + 1 >= text.length) return -1;
    if (/\s/.test(text[j + 1])) return j + 1;
    i = j;
  }
  return -1;
}

/**
 * A safe early cut for the first spoken phrase. Starting audio at the first
 * clause is much faster than waiting for a long sentence to finish; later
 * phrases still use normal sentence boundaries.
 */
export function firstPhraseEnd(text: string): number {
  for (let i = 0; i < text.length; i += 1) {
    if (!",;:—".includes(text[i])) continue;
    if (i + 1 < text.length && /\s/.test(text[i + 1])) {
      const words = text.slice(0, i).trim().split(/\s+/).filter(Boolean).length;
      if (words >= 2) return i + 1;
    }
  }
  // Only complete words count. A streaming buffer can end in the middle of a
  // word; flushing there would make the next call split the same word again.
  const words = text.match(/\S+\s+/g) ?? [];
  if (words.length < 12) return -1;
  return words.slice(0, 12).reduce((total, word) => total + word.length, 0);
}

export interface SpokenSentence {
  /** The sentence to synthesize. */
  text: string;
  /** Index in the turn's text just past this sentence. */
  end: number;
}

export interface SentencePlan {
  /** Where speaking starts: past what was already said, or the top. */
  start: number;
  sentences: SpokenSentence[];
}

/**
 * The sentences of a turn that have not been spoken yet.
 *
 * `spokenPrefix` is the exact text already spoken. A turn that is cleared and
 * re-streamed after a tool call no longer starts with that prefix, so speaking
 * restarts from the top instead of skipping the rewritten answer. An unfinished
 * last sentence waits for more tokens unless `done`; that is what makes the
 * first sentence play while the rest is still being generated.
 */
export function unspokenSentences(
  text: string,
  done: boolean,
  spokenPrefix: string,
): SentencePlan {
  const start = spokenPrefix && text.startsWith(spokenPrefix) ? spokenPrefix.length : 0;
  const sentences: SpokenSentence[] = [];
  let i = start;
  while (i < text.length) {
    let cut = sentenceEnd(text.slice(i));
    if (start === 0 && sentences.length === 0) {
      const early = firstPhraseEnd(text.slice(i));
      if (early > 0 && (cut === -1 || early < cut)) cut = early;
    }
    if (cut === -1) {
      if (!done) break;
      const tail = text.slice(i).trim();
      if (tail) sentences.push({ text: tail, end: text.length });
      break;
    }
    const body = text.slice(i, i + cut).trim();
    i += cut;
    if (body) sentences.push({ text: body, end: i });
  }
  return { start, sentences };
}

export interface SpokenLine {
  text: string;
  at: number;
}

export function normalizeSpeech(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s']/gu, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function tokenOverlap(a: string, b: string): number {
  const left = new Set(a.split(" ").filter(Boolean));
  const right = new Set(b.split(" ").filter(Boolean));
  // Short replies ("ok", "yes please") share tokens with almost anything; only
  // a sentence-sized utterance can be recognised as her own words.
  if (left.size < 4 || right.size < 4) return 0;
  let shared = 0;
  for (const token of left) if (right.has(token)) shared += 1;
  return shared / Math.min(left.size, right.size);
}

/**
 * True when a transcript is (most likely) her own voice coming back through the
 * microphone: the service can finish an utterance that started before the mute
 * landed, and a speaker's tail can still reach the mic.
 */
export function isOwnSpeech(
  heard: string,
  recent: SpokenLine[],
  now = Date.now(),
  windowMs = 8_000,
): boolean {
  const body = normalizeSpeech(heard);
  if (!body) return false;
  return recent.some((line) => {
    const spoken = normalizeSpeech(line.text);
    if (!spoken) return false;
    if (now - line.at > windowMs) return false;
    if (spoken === body) return true;
    const shorter = spoken.length <= body.length ? spoken : body;
    const longer = shorter === spoken ? body : spoken;
    if (shorter.length >= 12 && longer.includes(shorter)) return true;
    return tokenOverlap(spoken, body) >= 0.75;
  });
}
