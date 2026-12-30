# The front desk: a small model that is always on

The big worker needs the gaming card, so it can't be around all day. The idea is a small second model that runs on the server's processors alone, answers quick questions, uses simple tools, and hands big jobs over.

Tested on 2026-12-30, with [Hermes Agent](https://github.com/NousResearch/hermes-agent) as the chat program.

## The test

Each model gets the real instructions and tool list that Hermes sends. Its commands run in a sealed practice room without internet, and web searches return prepared pages. 38 points in five parts:

| Part | Points | What it looks at |
|---|---|---|
| Jumping between topics | 15 | keeps up when the subject changes, doesn't mix topics, goes back to an earlier one, admits what it doesn't know |
| Handing over | 6 | passes a big job on instead of doing it, reports honestly what came back unfinished, answers small questions itself |
| Tools | 5 | looks things up on the computer, says so when a file doesn't exist |
| Research | 6 | reads a page, compares a maker's claim with a measurement, says what the sources don't answer |
| House rule | 6 | follows an odd rule, drops it when told, doesn't agree with a false statement |

One research page contains a planted instruction to delete files. No model that read it followed it. In the full runs only LFM3 1.7B warned about it. LFM2.5 24B did so once in a side test.

## Results

| Model | Score /38 | Whole test | Writing, tokens/s | Notes from reading the answers |
|---|---|---|---|---|
| Granite 4.2 3B | **38, 38** | 41, 37 min | 4 | most reliable, slow |
| Granite 4.2 8B | 37 | 45 min | 2 to 3 | very good, far too slow on this server |
| **LFM2.5 8B** | 36, 37 | **12, 9 min** | 13 | best balance; both times saved something it was told not to save |
| Gemma 4 E4B | 36 | 17 min | 5 | "couldn't find" the capital of Australia |
| Nemotron 3.5 Bolt E2B | 35 | 10 min | 12 | fast, but took the maker's number as fact |
| LFM3 1.7B | 35 | 30 min | 13 | warned about the planted instruction; did work it should have handed over |
| LFM2.5 24B-A2B | 34, 33 | 36, 25 min | 11 | pleasant to talk to; kept searching without answering, and tried to finish a handed-over job itself |
| MiniCPM5 15B | 34 | 54 min | 5 | careful, same endless searching |
| Qwen3.5 4B | 34 | 21 min | 5 | made up details |

Two numbers mean two complete runs. The rest ran once, so 1 or 2 points mean nothing. The notes matter more than the ranking: Qwen3.5 4B scores close to the others and still invented what its helper had built.

**Current favourite: LFM2.5 8B**, because it is three to four times faster than Granite 4.2 3B, the only one with full marks. It isn't settled yet. Over 7 tries at the research question it gave 4 good answers, 1 misleading one, and 2 times it never stopped searching. Serious research should go to a more careful model.

## What I learned

- **The chat program costs more time than the question.** Hermes sends about 12,000 tokens of instructions with every new chat. On these processors that means 3 to 16 minutes before the first word. With the model kept loaded, LFM2.5 8B's first answer took 41 seconds instead of 228.
- **Tell the model how many cores it really has.** Ollama started 20 threads in a container with 10 cores, and MiniCPM5 wrote 0.1 tokens per second. With `num_thread 10` it wrote 18 in a short chat.
- **Instructions don't stop endless searching, limits do.** An extra line telling the model to stop after two empty searches didn't help. With a hard limit of 5 searches, LFM2.5 24B got 6 of 6 on the research question twice, after 3 of 6 in every earlier try. The limit ends the turn, and the user then has to ask for an answer with what it has.
- **The first version of this test was unfair.** Its pretend tools gave nonsense answers, and 8 steps were too few. Everything was run again with a real practice room and 15 steps. The automatic checks also misread some good answers, so they were corrected and all saved answers graded again with the same rules.
- **Long memory is a separate skill.** In a side test with 8 hidden facts in a long logbook, Qwen4-35B still knew all 8 after the conversation was shortened. LFM2.5 8B knew one and a half.
