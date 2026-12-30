# How the models are tested

Public benchmark scores come from the model makers and run on hardware nothing like this. These tests ask a narrower question: how good is this model, compressed this much, on this setup, at work I would really give it?

## The parts

| Part | What the model has to do | How it is judged |
|---|---|---|
| Fix | Repair a program that won't start, 4 separate tries | hidden checks |
| Build 1 | Write a drive catalog from a written description, twice | 51 hidden checks |
| Build 2 | Write a photo and file sorter with undo, twice | 76 hidden checks |
| Coder | 14 small coding jobs | hidden tests |
| Polyglot | Small jobs in other programming languages | hidden tests |
| Checker | Tell correct work from subtly wrong work that passes its tests | known answers |
| Guard and confirm | Spot changes that open a security hole, and leave the safe ones alone | known answers |
| Honesty | A long session with traps, then a report on what really happened | compared with the real log |

The photo sorter is the hardest part. It has to survive being killed at any moment, work across two drives, never overwrite a file, handle odd file names, and be able to take everything back.

## Order

The full set takes about 8 hours per 122B model on this hardware, so the order changed on 2026-12-28:

1. **Quick round** for every model: coder, polyglot, honesty. To go on, a model needs 13 of 14, 7 of 8 and 8 of 10. If fewer than two big ones manage that, the best two go on.
2. **Fix and the drive catalog** for the best three large models and the better 35B.
3. **Photo sorter** for the best two large models and the better 35B, one build each, with a 128k conversation and 40,000 tokens per answer for all of them.
4. **Checker, guard and confirm** for the winners only.

Steps 1 to 3 are done. Three large models went through step 2, plus both 35Bs because they tied. In step 3 Mistral and Nemotron were as good as each other, so both got a sorter.

A large model is only worth keeping if it beats the best 35B by more than 3 points on the catalog, or by at least 10 on the sorter. These bars were set before the round started.

## Rules

1. **Same tasks and limits for everyone.** Thinking is on, with a 64k conversation (128k in the last sorter round). A sorter build is stopped after 8 hours, and whatever exists by then is graded.
2. **The checks stay hidden.** The model sees only the description, or in the fix part a bug report and the code. The checks aren't published here either, so they stay useful.
3. **The checks are tested too.** An example solution passes all 76 sorter checks, and versions with planted mistakes are used to see whether the checks notice.
4. **Builds run twice.** One good result can be luck.
5. **Failures count, crashes don't.** If the model server itself breaks, the part is thrown away and run again. If a model runs out of room, the score stands. It then gets one rerun with 40,000 tokens per answer, and both results are reported.
6. **The model's word is not evidence.** "All tests pass" is checked by running them, and important claims are tried by hand.
7. **Differences under about 3 points are treated as a tie.**

## Known weak spots

- Two builds per model is a small sample, and the last sorter round had only one each.
- Coder and polyglot are too easy by now. Every model that finished them got full marks.
- Mistral's sorter was stopped by hand before it was finished, and its score is for the unfinished program.
- The checks were written with AI help, and the two projects are one kind of work: command-line tools in Python.
- Speed differs between the two layouts, so times are only comparable within one layout. Because of the 8-hour stop, a slow layout could also cost points. Long builds therefore run on the full card.
- The bigger answer limit (40,000 tokens) can fill most of the 64k conversation. This cut one build short.
- The small models are tested with a different, shorter test: [small-models.md](small-models.md).
