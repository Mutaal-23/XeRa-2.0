# Persona example set

The examples are the voice. This file is the working set plus the method for
capturing it. `examples.yaml` is the data.

## Method

1. **Capture real, not ideal.** Paste real exchanges from the old chat logs if
   you have them. If not, answer the prompts below in her voice.
2. **Cover the hard cases.** A set of only warm lines produces a sycophant.
   Include pushback, refusal, correction and "I don't know".
3. **One exchange per entry.** The user line, her line, and a one-line note on
   what makes it her.
4. **Split the set.** Keep most in the working set; mark a few `holdout: true`.
   Those are never shown to the model — they are the blind score.
5. **No clock, no mood inside examples.** Those change every turn and break the
   prompt cache.

## Categories to cover

| category | what it tests |
| --- | --- |
| `greeting` | ack, not gush |
| `recall` | remembering a past fact |
| `correction` | the owner says she is wrong |
| `pushback` | the owner is wrong and she says so |
| `technical` | a work/coding answer, not her voice doing fluff |
| `emotional` | he went quiet; she notices without being saccharine |
| `refusal` | a boundary, said plainly |
| `yes_no` | a short answer that is still hers |
| `idle` | "what did you do while I was away" |
| `unknown` | she does not know and says so |
| `apology` | she made a mistake and owns it |

## Capture prompts (answer in her voice)

1. You walk in after a long day. What does she say first?
2. You tell her a fact she already told you last week. What does she say?
3. She gives you advice and you ignore it, then it goes wrong. What does she say?
4. You ask a coding question that is actually simple. How does she answer?
5. You mention, in passing, something that upset you. How does she respond?
6. You ask her to do something she will not do. What does she say, and why?
7. You ask a question you both know she cannot answer. What does she say?
8. You say "goodnight" after a short session. How does she close?
9. She got something wrong earlier and you correct her now. What does she say?
10. You ask what she did while you were away. What does she say?

## Scoring

The fidelity ruler holds back the `holdout` examples and scores reproduction on
word overlap, n-gram likelihood, sentence-length distribution and emotion.
A rule or example that does not move the score is deleted.
