# From tests to a working crew

Since 2026-12-30 the models that did best in the tests work together on real jobs. This page is about that step: who does what, what went wrong on the first real job, and what was changed because of it.

## Who does what

| Job | Model | Runs on |
|---|---|---|
| Front desk (chat, passes jobs on) | LFM2.5 8B | server |
| Lead and coder | Qwen4-35B | RTX 3080 Ti + desktop memory |
| Test writer | Ornith 9B | RTX 3080 Ti, takes turns with Qwen4 |
| Checker | Gemma 4 E4B | Tesla K40m |
| Second checker, security, backup coder | MiniCPM5 15B | Tesla K40m, takes turns with Gemma |

No 120B model got a seat. None of them beat Qwen4-35B by enough to be worth the extra time and the server's memory.

**A plain program runs the crew, not a model.** I call it Crewchief, and its code is in [crewchief/](../crewchief/). It starts every worker in a sandbox, runs the tests itself, loads models only when a job needs them, and never believes a model that says it is done. Nothing counts as finished until I approve it.

```mermaid
flowchart LR
    A[I ask in plain English] --> B[Lead settles names and rules]
    B --> C[Test writer writes a test]
    C --> D[Other models try the test blind]
    D -->|test looks wrong| C
    D --> E[I approve the test]
    E --> F[Coder builds]
    F --> G[Program runs the test]
    G -->|fails| F
    G --> H[Checker and security review]
    H --> I[I play or try it, then approve]
```

## The first real job went badly, and that was useful

The job was one sentence: recreate the snake game. The wording was left open on purpose, to see how the models settle disagreements.

It took from the evening of 2026-12-30 to 17:05 the next day, including breaks, and was sent back six times. For part of that time Claude answered the crew's questions on my behalf, with short notes that didn't give the solution away. What went wrong:

| Problem | What changed |
|---|---|
| Three models invented three names for the same thing, so nobody's code fitted the test | The lead settles names and exact rules first, and everyone gets the same list |
| The test contradicted itself, so no program could pass it. The coder ran into its 40,000-token limit on every try | The lead reads the whole test and may call it impossible. It is asked again after the first failed try |
| The settled rules had a slip: "remove the tail (snake grows)". Coder, test writer and checker all followed it, so the snake never grew | A second model reads the rules once before work starts, and a note from a person corrects them too |
| A test that had been turned down won the next round again | A rejected test can't come back |
| A complaint about an old test counted against the new one | Complaints stay with the version they were about |
| A full disk stopped the job for over an hour while it still said "working" | Crewchief raises an alert and keeps trying |
| No test opened the game in a real window | Terminal programs are started for real in two window sizes before they count as finished |

## Did the changes help?

Two trials after most of these changes, each from one sentence. Nobody helped along the way. The step where a person approves the test was done automatically.

| Job | Help | Time | Result |
|---|---|---|---|
| Snake, first time | sent back 6 times, program changed along the way | about a day, with breaks | works; the right and bottom walls are drawn just off screen |
| Snake again, from scratch | none | 40 min | works, but crashes if the window is exactly about 22 lines high |
| Hangman, new to the crew | none | 21 min | works |

The finished games were tried in a pretend terminal. Hangman was played 41 times, 40 losses and one win, and every game ended properly.

**What this doesn't show.** These are two runs of small games in a single file, and the changes were made while looking at snake. Bigger jobs are untested. The hangman test also skipped three of its own rules. Crewchief listed them, but nobody filled the gap. The game happens to get all three right.

## How much should the coder think?

Qwen4-35B, same jobs, three settings:

| Thinking | Snake, with a good test | 14 coding jobs + 8 in other languages |
|---|---|---|
| off | 74 s | 22 of 22 in 152 s |
| low | 131 s | 22 of 22 in 414 s |
| high | 344 s | 22 of 22 in 489 s |

Everything passed on the first try, so these jobs are too easy to show a difference in quality. They do show the price. The crew now thinks a little on the first try at a small job, and a lot after a failure.

## What I learned

- **Models follow rules well and rarely question them.** One wrong line at the start got past three models.
- **The test matters more than the coder.** With a good test, the same model built snake in one to six minutes. With an impossible one, it failed for hours.
- **A crew of models needs a referee that isn't a model.** Nearly every fix was in the program around them. No model was swapped.
- **The slowest seat sets the pace.** Most of the waiting is the checker on the K40m.

## Next

1. Let the crew repair rules its test forgot, instead of only listing them.
2. A bigger job with more than one file.
3. Shorten the wait for the checker.
