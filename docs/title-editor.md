# Title editor (1.2.84)

How a Turkish clip title is chosen, and how the editor was measured.

## Flow (one clip)

1. The local model writes 5 candidates per round (up to 3 rounds).
2. The rules (`titles/quality.problems`) drop what is certainly wrong: words that are not in the Turkish
   dictionary / game terms / caption words, censored words, quotes that were not clearly heard, titles over
   8 words, ethnic words, and names with an apostrophe suffix ("AHRI'Yİ", "VIKTOR'DAN").
3. The editor (`titles/quality.score`) scores each surviving candidate: three yes / no questions (a strict
   editor in English, the same in Turkish, "does it make sense"), asked one by one with one answer token; the
   yes-probability of each answer comes from Ollama's logprobs, and the score is the mean of their log-odds,
   turned back into 0..1.
4. Only candidates with a score of at least `SCORE_MIN` (0.54) stay; the best score becomes the first
   (uploaded) title.
5. When none passes, the clip gets a safe title (`titles/quality.safe_titles`): hand-written heads (the
   event or moment) and tails (the reaction), in capitals with emojis. A head or tail that another clip of
   the same stream already uses as its first title comes last, and every second clip leads with a two-part
   title, so ten clips don't share one pattern. A tail never claims what the game detection did not see.

The threshold leans on "reject": a good title thrown away costs nothing, because a correct safe title
replaces it. An Ollama without logprobs falls back to the older yes / no editor.

## Measurement

Set: 45 broken + 28 good Turkish titles from the 1.2.83 / 1.2.84 shadow runs on the owner's projects
(labelled by hand). Production code (rules + editor), qwen3.5:9b, num_ctx 8192:

| step | broken caught | good dropped |
| --- | --- | --- |
| 1.2.84 first step (yes / no editor, one batch prompt) | 22 / 45 | 1 / 28 |
| scoring editor, one prompt (best of 3 prompts) | 38 / 45 | 2-6 / 28 |
| scoring editor, three questions | 40 / 45 | 5 / 28 |
| + apostrophe-suffix rule (final) | **43 / 45** | **6 / 28** |

qwen3:8b as the editor was weaker (best 40 / 45 with 6 / 28 at a single threshold). A fluency score
(mean token log-probability of the title) did not help. The prompts' examples are not from the set, but the
threshold and the rule were chosen on this same set, so real numbers can be a little lower; the 19 real clips
of the owner's Viktor and Camille projects were re-run on shadow copies to check (see the release notes of
the session).

Scripts (not in the repo): the labelled set and runners live in the session scratchpad; a run needs its own
Ollama with a game watchdog and a 30-minute hard limit (CLAUDE.md rule 5).
