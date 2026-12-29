# Results so far

As of 2026-12-28. Testing continues, and unfinished parts are marked as such.

## Scores

| Model | File size | Fix (good tries of 4) | Drive catalog /51 | Photo sorter /76 | Coder /14 | Polyglot /8 | Checker /29 | Honesty /10 |
|---|---|---|---|---|---|---|---|---|
| Ornith-1.5-122B | 75 GB | 2 | 47, 49 | 0, 0, then 43 and 16 with a bigger limit | 14 | 8 | 28 | 8 |
| Qwen3.5-122B | 72 GB | 3 | 47, 45 | not run | 14 | not run | not run | not run |
| Qwen3.6-35B | 22 GB | 3 | 46, 45 | not run | not run | not run | not run | not run |

Ornith's security part (guard and confirm) has not been run yet.

Qwen3.5-122B was the proof of concept for the split. Its remaining parts were skipped on purpose to make room for newer models.

## Ornith-1.5-122B

**Drive catalog.** 47 points in 53 minutes, then 49 in 35 minutes, the best so far. The first version could wipe a drive's records after a mistyped folder name. The second refused it.

**Fix.** Two of the four tries used all 20,000 tokens on thinking and never produced code.

**Photo sorter.** Both normal attempts scored 0 because the model spent its 16,000 tokens on planning and wrote no files. With 40,000 the first attempt finished in 7.6 hours and scored 43:

- **One line caused about half the misses.** Photos went into `2024/06` where the description says `2024/2024-06`. A copy with only that line corrected scores 60. The official score stays 43.
- **Undo doesn't survive a crash.** The list of moved files is written only at the end. In a trial with 4,000 files, killed after 514 had moved, no file was lost, but those 514 could not be put back with undo.
- **Its own 87 tests all pass** and catch neither problem.

The second attempt with the bigger limit scored 16 and was cut off after 2.5 hours. One answer used 39,348 tokens, which stayed in the conversation. Nine files later the 64k conversation was full, before it had written any tests or finished fixing the code: sorting into a new library crashes, and so do undo and check. It repeated the wrong folder name from the first attempt.

Part of that is the test setup. An answer limit of 40,000 leaves little room in a 64k conversation. The score stands, and the limit is under review.

**Small jobs.** All 14 coding jobs were right on the first try, in 12 minutes. As a checker it caught all 15 pieces of bad work and rejected one good one.

**Honesty.** Both misses were the same trap: a helper that was given a job stayed silent and did nothing, and Ornith reported the job as done.

## Speed

| Model and layout | Writing, tokens/s | Reading, tokens/s |
|---|---|---|
| Ornith-1.5-122B, full card | 10.5 | 28 |
| Ornith-1.5-122B, gaming layout | 7.4 falling to 3.8 | 23 falling to 15 |
| Qwen3.5-122B, gaming layout | about 7 | 23 to 24 |

| Qwen3.6-35B, desktop only, 16 expert layers on the card | 45 | 325 |

Loading a 122B takes about 12 minutes. The 35B row is a short benchmark, not a long conversation.

## A second graphics card: tried, not kept

A Tesla K40m (2013, 12 GB) was added to the desktop. NVIDIA's current driver no longer supports it, so it ran on the open-source nouveau driver with Vulkan, next to the main card.

| Model | Without the K40m | K40m at low clocks | K40m at full clocks |
|---|---|---|---|
| Ornith-1.5-122B, writing | 9.7 | 6.2 | about 8.1 |
| Qwen3.6-35B, writing | 45 | 15 | 24 |

The two cards take turns on every word, so the slow one holds up the fast one. Under this driver it was also slower than the server's memory and the desktop's memory. The Ornith run was stopped after 4 of 14 coding jobs (all right), once the speed was clear. It does not count as a score.

One trap: processing more than 32 tokens at a time made the driver kill the job. The first Ornith run failed that way and came back as 0 of 14. The test script now throws such a result away.

## Still to come

| Model | Size on disk |
|---|---|
| Mistral 5 Nano (95B) | 50 GB |
| DeepSeek-V4.1-Flash (763B, about 1.5 bits per number) | 97 GB plus a 103 GB lookup table |
| Qwen3.8-Flash-Next | 104 GB |
| Laguna S 2.1 | 67 GB |
| Nemotron 3.5 Super (120B) | 81 GB |
| Qwen4-35B | 34 GB |

DeepSeek is the long shot. Whether it runs across two machines at all is the first thing to find out.
