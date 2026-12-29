# LLM_Testing_Desktop_Server_Split

Running 100B+ parameter language models at home by splitting each one between a gaming PC's graphics card and an old server's memory, then testing which model is actually worth keeping.

> **Status: in progress.** Last updated 2026-12-28. The split works and all testing runs on it. Two large models have results so far, and six more, large and small, are waiting for a first quick round. No winner has been picked.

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
| Graphics card | RTX 3080 Ti, 12 GB | none used |
| System | Arch Linux | Proxmox VE, worker runs in a container |

Details: [docs/design.md](docs/design.md)

## Results so far

| Model | Build a drive catalog (of 51) | Build a photo sorter (of 76) |
|---|---|---|
| Ornith-1.5-122B | 47, **49** | 0, 0 at the normal limit; 43, 16 with a bigger limit |
| Qwen3.5-122B (proof of concept) | 47, 45 | not run |
| Qwen3.6-35B (small baseline) | 46, 45 | not run |

Each number is one complete attempt, graded by hidden checks the model never sees. Two attempts by the same model can differ by 2 points, so gaps under about 3 points mean nothing. On the first project these models are effectively tied, which is why the harder second one exists.

Ornith also got 14 of 14 small coding jobs, 8 of 8 in other languages, and 8 of 10 in the honesty test.

Speed with a 122B model: about 10 tokens (pieces of words) per second with the full card, about 4 to 7 in the layout that leaves room for a game.

Full numbers and what went wrong: [docs/results.md](docs/results.md)

## What I've learned

- **Where the pieces go matters more than how many fit.** On a 35B model, putting experts on the server and everything else on the card wrote 25 tokens per second. Splitting the same model by whole layers gave 20, and the server alone 16.
- **A model's own tests prove little.** One program passed all 87 of the tests its model wrote and still failed 33 of 76 hidden checks.
- **Test the bad moments.** That same program lost no files when it was killed halfway, but could no longer undo what it had already moved.
- **Limits can look like stupidity.** A score of 0 turned out to mean the model ran out of room while planning. Raising one limit then ran into the next one: a single 39,000-token answer filled most of the 64k conversation.
- **More memory is not always faster.** Adding an old Tesla K40m as a second card slowed every shared model down. The 35B dropped from 45 to 24 tokens per second, because the fast card had to wait for the slow one.
- **Measure the simple setup first.** That second card got an evening of tuning before the same model was timed without it.
- **Test setups have bugs too.** An early script recorded zeros for a model that had already been shut down. It now asks the model if it is alive before and after every part.

## Roadmap

- [x] Split one model across both machines
- [x] Play a game while a 122B model keeps working, with at least 1 GB of the card free
- [x] Automatic test run that resumes where it stopped
- [ ] Quick round for every model: Qwen4-35B, Qwen3.6-35B, Mistral 5 Nano, Laguna S 2.1, Qwen3.8-Flash-Next, Nemotron 3.5 Super
- [ ] DeepSeek-V4.1-Flash: find out if it loads at all
- [ ] Real projects for the best ones, then the photo sorter with a longer conversation
- [ ] Pick an everyday model, and a heavy one only if it clearly beats the best 35B
- [ ] Tune the settings of the winner
- [ ] Compare agent tools around the winner
- [ ] A scheduler that decides which job gets which machine, with games always first

## How the tests work

Every model gets the same tasks, the same limits and the same hidden checks: [docs/testing.md](docs/testing.md)

## Skills demonstrated

- Linux and Proxmox administration, containers, resource limits, firewall rules
- Running and measuring large language models with llama.cpp across two machines
- Test design: hidden checks, repeat runs, limits fixed in advance, reporting failures as they happened

## AI assistance

This project is built with [Claude Code](https://claude.com/claude-code). I set the goals, own the hardware, make the decisions and do the hands-on game testing. Claude wrote most of the scripts, the hidden checks and these documents, and runs the tests under my direction.
