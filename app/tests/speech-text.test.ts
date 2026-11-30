/**
 * Rules that decide what she says, and when a transcript is her own voice.
 *
 * Run with `npm test` (Node's built-in runner, no extra dependency).
 */
import assert from "node:assert/strict";
import test from "node:test";

import { firstPhraseEnd, isOwnSpeech, sentenceEnd, stripStageDirections, unspokenSentences } from "../src/lib/spokenText.ts";

test("sentenceEnd waits for whitespace after a terminator", () => {
  assert.equal(sentenceEnd("Hello."), -1);
  assert.equal(sentenceEnd("Hello. "), 6);
  assert.equal(sentenceEnd("Wait... what"), 7);
  // A decimal point is not a sentence end.
  assert.equal(sentenceEnd("It is 3.5 seconds"), -1);
});

test("stage directions are never spoken", () => {
  assert.equal(
    stripStageDirections("(she smiles)\nOf course I remember."),
    "Of course I remember.",
  );
  assert.equal(stripStageDirections("*leans in* Tell me more."), "Tell me more.");
  assert.equal(stripStageDirections("   "), "");
});

test("a streamed turn is spoken exactly once, sentence by sentence", () => {
  const full = "First one here. Second one follows. Third and last.";
  let text = "";
  let spoken = "";
  const said: string[] = [];

  for (const piece of full.match(/.{1,5}/gs) ?? []) {
    text += piece;
    const done = text === full;
    const plan = unspokenSentences(text, done, spoken);
    let from = plan.start;
    for (const sentence of plan.sentences) {
      said.push(sentence.text);
      from = sentence.end;
    }
    spoken = text.slice(0, from);
  }

  assert.deepEqual(said, ["First one here.", "Second one follows.", "Third and last."]);
  assert.equal(said.join(" "), full);
});

test("the first clause can start speaking before the sentence finishes", () => {
  const text = "Hello Hera, this is a longer explanatory sentence that keeps arriving.";
  assert.equal(firstPhraseEnd(text), "Hello Hera,".length);
  assert.deepEqual(
    unspokenSentences(text, false, "").sentences.map((sentence) => sentence.text),
    ["Hello Hera,"],
  );

  const unpunctuated = "one two three four five six seven eight nine ten eleven twelve thirteen";
  const first = unspokenSentences(unpunctuated, false, "").sentences[0];
  assert.equal(first.text, "one two three four five six seven eight nine ten eleven twelve");

  // A partial streaming word is never an early boundary, and the flush happens
  // only once per turn rather than again after every spoken prefix.
  assert.equal(firstPhraseEnd("one two three four five six seven eight nine ten eleven twel"), -1);
  const plan = unspokenSentences(unpunctuated, false, first.text);
  assert.deepEqual(plan.sentences, []);
});

test("replayed tokens and a rewritten turn cannot double a sentence", () => {
  const progress = "One.";

  // The same text arrives again (a replayed frame): nothing new is spoken.
  assert.deepEqual(unspokenSentences("One. ", false, progress).sentences, []);
  assert.deepEqual(
    unspokenSentences("One. Two. an", false, progress).sentences.map((s) => s.text),
    ["Two."],
  );

  // A cleared turn keeps what was already said ...
  assert.deepEqual(
    unspokenSentences("One. Two. Three.", true, progress).sentences.map((s) => s.text),
    ["Two.", "Three."],
  );

  // ... but a rewrite that no longer starts with it is spoken from the top,
  // instead of being skipped as if it had been heard.
  assert.deepEqual(
    unspokenSentences("Actually, never mind.", true, progress).sentences.map((s) => s.text),
    ["Actually, never mind."],
  );

  // A fully spoken turn stays quiet.
  assert.deepEqual(unspokenSentences("One. Two. Three.", true, "One. Two. Three.").sentences, []);
});

test("her own voice coming back through the microphone is recognised", () => {
  const now = 1_000_000;
  const recent = [
    { text: "Of course I remember the evening we walked down to the river.", at: now - 900 },
    { text: "Mm.", at: now - 500 },
  ];

  assert.equal(
    isOwnSpeech("of course I remember the evening we walked down to the river", recent, now),
    true,
  );
  // A transcript of the tail of the same sentence.
  assert.equal(isOwnSpeech("walked down to the river", recent, now), true);
  // A short reply that merely shares a word is the owner, not an echo.
  assert.equal(isOwnSpeech("Ok", recent, now), false);
  // Stale speech is not an echo any more.
  assert.equal(
    isOwnSpeech("Of course I remember the evening we walked down to the river", recent, now + 20_000),
    false,
  );
});
