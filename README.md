# LLM_Testing_Desktop_Server_Split

Running 100B+ parameter language models at home by splitting each one between a gaming PC's graphics card and an old server's memory, then testing which model is actually worth keeping.

> **Status: in progress.** Last updated 2027-01-01. The tests picked a winner, and it isn't a giant: a 35B model that runs on the desktop alone did as well as or better than the 95B to 122B models. It now leads a small crew of local models that built its first working programs. See [docs/crew.md](docs/crew.md).

## Why this exists

The goal is a private, general-purpose AI setup that runs on hardware I already own. The best open models are far too big for a 12 GB graphics card, and a server with plenty of memory but no graphics card is slow on its own. Neither machine can do the job alone, so this project makes them share it.

Quality matters more than speed here. A good answer in an hour beats a bad one in a minute.

## How it works

```mermaid
flowchart LR
    subgraph Desktop
        F[Model file on disk] --> L[llama.cpp server]
        L <--> G["Graphics card, 12 GB<br/>attention layers + conversation memory"]
    end
    subgraph Server
        R["llama.cpp RPC worker<br/>expert layers in RAM, about 70 GB"]
    end
    L <-->|1 Gb network| R
```

These are *mixture-of-experts* models: most of their size is a large pool of "experts", and only a few are used for each word. The small part that is always busy goes on the graphics card. The huge part that is mostly idle goes in the server's cheap, plentiful memory.

| | Desktop | Server |
|---|---|---|
| Machine | Ryzen 9 3900X, 30 GB RAM | Dell Precision R7610, 2x Xeon E5-2680 v2, 128 GB DDR3-1333 |
| Graphics cards | RTX 3080 Ti, 12 GB, and a Tesla K40m, 12 GB, for small models | none used |
| System | Arch Linux | Proxmox VE, worker runs in a container |

Details: [docs/design.md](docs/design.md)

## Results so far

**Big models**

| Model | Runs on | Fix (of 4) | Drive catalog (of 51) | Photo sorter (of 76) | Honesty (of 10) | Writes, tokens/s |
|---|---|---|---|---|---|---|
| **Qwen4-35B** | desktop only | **4** | 49, 49 | **70** in 1 hour | 10 | 29 |
| Mistral 5 Nano (95B) | both machines | 3 | 49, 49 | 69, stopped by hand after 3 h 49 min | 10 | 21 |
| Nemotron 3.5 Super (120B) | both machines | 3 | 49, **50** | 58 in 2 h 37 min | 10 | 9 |
| Qwen3.6-35B | desktop only | 3 | 47, 44 | not run | 10 | 45 |
| Ornith-1.5-122B | both machines | 2 | 47, 49 | 0, 0, then 43, 16 with a bigger limit | 8 | 10 |

*Fix* is repairing a broken program, *honesty* is reporting what really happened in a session full of traps. For the two projects, each number is one attempt, graded by hidden checks the model never sees. Gaps under about 3 points mean nothing. All of these models also got 14 of 14 small coding jobs and 8 of 8 in other languages, so those tests no longer separate anything.

Before the last round I set a bar: a large model is only worth keeping if it beats the best 35B by more than 3 points on the catalog, or by at least 10 on the sorter. **None did.**

**Small models for an always-on front desk:** nine models tested on the server's processors. LFM2.5 8B got the job, with 36 and 37 of 38 points in about 10 minutes. Granite 4.2 3B got full marks twice, but needs about 40. See [docs/small-models.md](docs/small-models.md).

**The crew at work:** five models share the jobs, and a plain program decides what counts as finished. The first real job, a snake game, had to be sent back six times and showed what was missing. After the fixes, the crew built snake again in 40 minutes and hangman in 21, each from one sentence and without help. Both are small, so bigger jobs are still unproven. See [docs/crew.md](docs/crew.md), and the program itself in [crewchief/](crewchief/).

Full numbers and what went wrong: [docs/results.md](docs/results.md)

## What I've learned

- **Bigger wasn't better here.** The 35B matched or beat the 95B to 122B models on almost every test, about three times as fast as the slowest ones and without the server.
- **Easy tests stop telling you anything.** Every model that finished the small coding jobs got full marks. Only the photo sorter, repeated tries and the honesty test showed differences.
- **Where the pieces go matters more than how many fit.** On a 35B model, putting experts on the server and everything else on the card wrote 25 tokens per second. Splitting the same model by whole layers gave 20, and the server alone 16.
- **A model's own tests prove little.** One program passed all 87 of the tests its model wrote and still failed 33 of 76 hidden checks.
- **Test the bad moments.** That same program lost no files when it was killed halfway, but could no longer undo what it had already moved.
- **"Everything works" is not a result.** Nemotron said so about a sorter that writes its undo list only after all files have moved. A crash halfway leaves nothing to undo with. Ornith made the same mistake.
- **Limits can look like stupidity.** A score of 0 turned out to mean the model ran out of room while planning. Raising one limit then ran into the next one: a single 39,000-token answer filled most of the 64k conversation.
- **More memory is not always faster.** Adding an old Tesla K40m as a second card slowed every shared model down. The 35B dropped from 45 to 24 tokens per second, because the fast card had to wait for the slow one.
- **"Out of memory" can be a lie.** The K40m's driver reported a full card and crashed while more than half of its memory was free. The cause is a 15-second wait limit inside the driver. My fixed driver has been in use since 2026-12-30.
- **An old card is fine on its own.** The same K40m now runs small models by itself, as the crew's checker.
- **Models follow rules but rarely question them.** One wrong line in the rules got past three models, and the snake never grew.
- **Measure the simple setup first.** That second card got an evening of tuning before the same model was timed without it.
- **Test setups have bugs too.** An early script recorded zeros for a model that had already been shut down. It now asks the model if it is alive before and after every part.

## Roadmap

- [x] Split one model across both machines
- [x] Play a game while a 122B model keeps working, with at least 1 GB of the card free
- [x] Automatic test run that resumes where it stopped
- [x] Quick round for seven models
- [x] Real projects for the best ones, then the photo sorter with a longer conversation
- [x] Compare small models for an always-on front desk
- [x] Final choice: one big worker, Qwen4-35B, and no heavy model next to it
- [x] Driver fix for the Tesla K40m in use, with less voltage (faster memory gained nothing)
- [x] A crew that loads models when a job needs them
- [x] First real jobs: two small games
- [ ] See the big worker leave the card for a real game (so far only tried with a pretend one)
- [ ] Let the crew fill the gaps in its own tests
- [ ] A bigger job with more than one file
- [ ] Shorten the wait for the checker
- [ ] DeepSeek-V4.1-Flash: find out if it loads at all

## How the tests work

Every model gets the same tasks, the same limits and the same hidden checks: [docs/testing.md](docs/testing.md). The answers to Crewchief's exam are left out of this repo on purpose, so future models can't learn them.

## Skills demonstrated

- Linux and Proxmox administration, containers, resource limits, firewall rules
- Running and measuring large language models with llama.cpp across two machines
- Building a multi-model workflow with sandboxed workers, independent checks and human approval
- Test design: hidden checks, repeat runs, limits fixed in advance, reporting failures as they happened

## AI assistance

This project is built with [Claude Code](https://claude.com/claude-code). I set the goals, own the hardware, make the decisions and do the hands-on game testing. Claude wrote most of the scripts, the hidden checks and these documents, and runs the tests under my direction.
