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

## Rules

1. **Same tasks and limits for everyone.** Thinking is on, with a 64k conversation. A sorter build is stopped after 8 hours, and whatever exists by then is graded.
2. **The checks stay hidden.** The model sees only the description, or in the fix part a bug report and the code. The checks aren't published here either, so they stay useful.
3. **The checks are tested too.** An example solution passes all 76 sorter checks, and versions with planted mistakes are used to see whether the checks notice.
4. **Builds run twice.** One good result can be luck.
5. **Failures count.** If a model runs out of room, the score stands. It then gets one rerun with 40,000 tokens per answer, and both results are reported.
6. **The model's word is not evidence.** "All tests pass" is checked by running them, and important claims are tried by hand.
7. **Differences under about 3 points are treated as a tie.**

## Known weak spots

- Two builds per model is a small sample.
- The checks were written with AI help, and the two projects are one kind of work: command-line tools in Python.
- Speed differs between the two layouts, so times are only comparable within one layout. Because of the 8-hour stop, a slow layout could also cost points. Long builds therefore run on the full card.
- The bigger answer limit (40,000 tokens) can fill most of the 64k conversation. This cut one build short.
- The 35B baseline was built on a different runner (Ollama, server only) than the 122B models.
