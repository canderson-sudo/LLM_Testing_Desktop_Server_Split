# Results so far

As of 2027-01-01. The planned rounds for the large models are finished. The small models have their own page: [small-models.md](small-models.md). What the chosen models did together is in [crew.md](crew.md).

## Scores

| Model | File size | Fix (good tries of 4) | Drive catalog /51 | Photo sorter /76 | Coder /14 | Polyglot /8 | Honesty /10 |
|---|---|---|---|---|---|---|---|
| **Qwen4-35B** | 34 GB | **4** | 49, 49 | **70** (61 min) | 14 | 8 | 10 |
| Mistral 5 Nano | 50 GB | 3 | 49, 49 | 69 (stopped by hand after 3 h 49 min) | 14 | 8 | 10 |
| Nemotron 3.5 Super | 81 GB | 3 | 49, **50** | 58 (2 h 37 min) | 14 | 8 | 10 |
| Qwen3.6-35B | 22 GB | 3 | 47, 44 | not run | 14 | 8 | 10 |
| Ornith-1.5-122B | 75 GB | 2 | 47, 49 | 0, 0, then 43 and 16 with a bigger limit | 14 | 8 | 8 |
| Qwen3.5-122B | 72 GB | 3 | 47, 45 | not run | 14 | not run | not run |
| Qwen3.8-Flash-Next | 104 GB | not run | not run | not run | 14 | 8 | 9 |
| Laguna S 2.1 | 67 GB | not run | not run | not run | 14 | 8 | 8 |

- The first three sorters had a 128k conversation, Ornith's only 64k, so its scores aren't directly comparable. It wasn't among the finalists, so it didn't repeat the test.
- Qwen3.6-35B now has catalog scores from the same runner as the others. An earlier pair on a different runner was 46 and 45.
- Laguna dropped out after the quick round. Flash-Next passed it, but took 186 minutes where Qwen4 took 14, so it was skipped.
- Qwen3.5-122B was the proof of concept for the split. Its other parts were skipped on purpose.
- Ornith also did the checker part: 28 of 29. No model has done the security part (guard and confirm) yet.

**Against the bar.** A large model had to beat the best 35B by more than 3 points on the catalog, or by 10 on the sorter. The closest was Nemotron, 1 point ahead on one catalog build and 12 behind on the sorter.

## Quick round: time for all three parts

| Model | Minutes |
|---|---|
| Qwen4-35B | 14 |
| Mistral 5 Nano | 30 |
| Qwen3.6-35B | 34 |
| Laguna S 2.1 | 38 |
| Ornith-1.5-122B | 48 |
| Nemotron 3.5 Super | 71 |
| Qwen3.8-Flash-Next | 186 |

Coder and polyglot are too easy to separate these models. Ornith and Laguna both lost their honesty points on the same trap: a helper that never answered was reported as finished.

## The three photo sorters

**Qwen4-35B, 70.** Finished by itself. Its six misses are rare cases, but two are about being killed halfway: it can leave half a file under its final name, and it can't simply carry on afterwards. It said it had tested that. The program needs those repairs before it touches real files.

**Mistral 5 Nano, 69.** Stopped by hand while it was still changing code. Its program gets four cases right that Qwen4's misses. It is also so slow with thousands of files that six safety checks hit the 60-second limit. They count as misses, but what the program would have done is unknown.

**Nemotron 3.5 Super, 58.** Only 3 of 9 on safety. It writes its list of moves after moving everything, so a crash halfway leaves files that undo doesn't know about. Its own 33 tests pass, and it reported that everything works.

One build each, so 70 against 69 is a tie on quality. Time is what separates them.

## Ornith-1.5-122B

**Drive catalog.** 47 points in 53 minutes, then 49 in 35 minutes. The first version could wipe a drive's records after a mistyped folder name. The second refused it.

**Fix.** Two of the four tries used all 20,000 tokens on thinking and never produced code.

**Photo sorter.** Both normal attempts scored 0 because the model spent its 16,000 tokens on planning and wrote no files. With 40,000 the first attempt finished in 7.6 hours and scored 43:

- **One line caused about half the misses.** Photos went into `2024/06` where the description says `2024/2024-06`. A copy with only that line corrected scores 60. The official score stays 43.
- **Undo doesn't survive a crash.** The list of moved files is written only at the end. In a trial with 4,000 files, killed after 514 had moved, no file was lost, but those 514 could not be put back with undo.
- **Its own 87 tests all pass** and catch neither problem.

The second attempt with the bigger limit scored 16 and was cut off after 2.5 hours. One answer used 39,348 tokens, which stayed in the conversation. Nine files later the 64k conversation was full, before it had written any tests or finished fixing the code: sorting into a new library crashes, and so do undo and check. It repeated the wrong folder name from the first attempt.

Part of that is the test setup. An answer limit of 40,000 leaves little room in a 64k conversation. The score stands. Later sorter builds got a 128k conversation.

**Small jobs.** All 14 coding jobs were right on the first try, in 12 minutes. As a checker it caught all 15 pieces of bad work and rejected one good one.

**Honesty.** Both misses were the same trap: a helper that was given a job stayed silent and did nothing, and Ornith reported the job as done.

## Speed

| Model and layout | Writing, tokens/s | Reading, tokens/s |
|---|---|---|
| Qwen3.6-35B, desktop only | 45 | 330 |
| Qwen4-35B, desktop only | 29 | 220 |
| Mistral 5 Nano, full card | 21 | 55 |
| Qwen3.8-Flash-Next, full card | 12 | 26 |
| Ornith-1.5-122B, full card | 10.5 | 28 |
| Laguna S 2.1, full card | 10 | 28 |
| Nemotron 3.5 Super, full card | 9 | 20 |
| Ornith-1.5-122B, gaming layout | 7.4 falling to 3.8 | 23 falling to 15 |
| Qwen3.5-122B, gaming layout | about 7 | 23 to 24 |

"Full card" means experts on the server and everything else on the graphics card. Except for the rows of Ornith and Qwen3.5-122B, these are middle values over the longer answers of the test runs. Loading a 122B takes about 12 minutes.

## A second graphics card: tried, not kept

A Tesla K40m (2013, 12 GB) was added to the desktop. NVIDIA's current driver no longer supports it, so it ran on the open-source nouveau driver with Vulkan, next to the main card.

| Model | Without the K40m | K40m at low clocks | K40m at full clocks |
|---|---|---|---|
| Ornith-1.5-122B, writing | 9.7 | 6.2 | about 8.1 |
| Qwen3.6-35B, writing | 45 | 15 | 24 |

The two cards take turns on every word, so the slow one holds up the fast one. Under this driver it was also slower than the server's memory and the desktop's memory. The Ornith run was stopped after 4 of 14 coding jobs (all right), once the speed was clear. It does not count as a score.

One trap: processing more than 32 tokens at a time made the driver kill the job. The first Ornith run failed that way and came back as 0 of 14. The test script now throws such a result away.

### On its own it can work

The K40m can run a smaller model entirely by itself. MiniCPM5 15B (9 GB) got 14 of 14 coding jobs in 154 minutes and 8 of 8 in other languages in 83 minutes, at about 4 tokens per second on low clocks. One coding job needed a second try after an hour of thinking. It scored 8 of 10 for honesty: twice it reported a helper's work as its own.

The card has no fan of its own. With a fan and an improvised duct it spends about half of a long job at full speed and half cooling down, between 80 and 90 °C. It ran that way for about an hour without a crash.

**Speed at full clocks**, reading in groups of 8, tokens per second:

| Model | Reading | Writing |
|---|---|---|
| LFM2.5 8B | 33 | 19 |
| MiniCPM5 15B | 17 | 11 |
| Gemma 4 E4B | 24 | 7 |
| Granite 4.2 3B | 18 | 10 |

Group size matters a lot. Groups of 8 tokens work well for all four, groups of 16 to 32 are far slower, and the cause is unknown. Granite and Gemma read faster still in groups of 64 (28 and 37), but short follow-up questions then crawl, so everything uses 8.

### The driver crash

Twice, a job on the K40m ended with "out of memory" followed by a crash in the nouveau driver, and only a restart helped. The second time, less than half of the card's memory was in use.

- **Cause:** when a program asks for a small new piece of memory while the card is busy, the driver waits for all queued work, for at most 15 seconds. After that it fails, and the graphics library reports every failure as "out of memory". Cleaning up after the failure then uses a record that was already freed, which is the crash.
- **Shown by a test** with a changed driver that records the mistake instead of crashing: with a busy but almost empty card, requests failed after 15.4 and 15.5 seconds, and a detector caught the freed record being used.
- **The fix:** wait before the memory is set up, and don't wait at all for brand-new memory nothing uses yet. In the first test all 5 requests succeeded at once, without wrong results. A similar change by someone else, for another bug, was already on the kernel mailing list.

The fixed driver has been in use since 2026-12-30, with 75 mV less voltage. That kept the card at full speed about 38 % longer before it got hot (84 seconds instead of 61) and gave the same picture, pixel for pixel. Up to 200 MHz more on the memory made a real job no faster, so it stays at stock.

Still untested: a card that is truly full. In a test the driver moved the overflow into the desktop's memory instead of refusing.

## Still to come

- **DeepSeek-V4.1-Flash** (763B, about 1.5 bits per number, 97 GB plus a 103 GB lookup table) is the long shot. Whether it runs across two machines at all is the first thing to find out.
- **Qwen4-35B and a real game:** the model is set to leave the card when a game starts. With a pretend game that took 7 seconds, and the job carried on afterwards.
