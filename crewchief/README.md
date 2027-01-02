# Crewchief

A small company of local AI models. Models do the work and give opinions; **a plain program keeps the records and decides what counts as finished.**

Small models often say a job is done when it isn't. Crewchief never takes their word for it:

- **You ask in plain English.** The lead drafts task slips, the program checks them against the real project and tries each test first, and nothing starts until you confirm.
- **No test yet? One gets written first.** A different model from the coder writes it, the program proves it fails today for the right reason, another model works out the expected answers without seeing them, and reviews it, and you approve it before any work starts. The coder can't touch it.
- **Bigger requests become a chain of small jobs.** A job that builds on another waits until you approve that one.
- **A test has to notice missing work.** The program empties each part of the work in turn. If the test still passes, it asks for one more check, and only keeps it when it catches a mistake and real work passes it.
- **Finished programs are started for real.** Python programs are opened in a pretend terminal, with a few keys pressed or answers typed. A hangman game once passed its test and every review, and crashed before its first question. A crash like that now goes back to the coder.
- **The program starts every worker,** so no model can claim it handed work to someone.
- **Each try happens in a throwaway copy** of the project, inside a sandbox. The worker cannot see your home folder and has no network. One guarded door lets it ask its model questions and nothing else.
- **Every step is watched.** A model that keeps repeating itself or keeps failing is cut off, and the next one takes over.
- **A second try starts from the first one,** with the complaint attached, so a worker corrects its work instead of starting over.
- **Real file changes are compared with the slip.** Touching any other file, including the test, fails the try.
- **The program runs the check itself,** with no network access.
- **A different model reviews the change.** An unclear review counts as a rejection.
- **A rejection has to be shown.** The reviewer gives one example that breaks the code and the program tries it. If the code handles it fine, the rejection is cancelled and you see the doubt instead.
- **A security reviewer looks for holes.** A second model checks each finding, and what's left is shown to you before you approve.
- **After two failures a different model takes over,** starting fresh. If it fails too, the lead gives advice for one last try, and then it goes up to a person.
- **Nobody checks their own work.** When the backup writes, the usual coder's model does the review.
- **Nothing reaches the main branch until you approve it.** The check runs once more on the combined result first.
- **A desktop notification tells you when something needs you.** While a game runs it stays quiet, and afterwards you get one for everything that is waiting.
- **Only you can decide.** Approving, rejecting and starting need a key that is made on first use (`~/.config/crewchief/key`). Every decision is recorded, with where it came from, and shows a notification, so one you did not make stands out.
- **Approved work can be taken out again** with Undo. It adds a commit that reverses the change, so nothing is lost.
- **Every step is recorded in a chained log,** so an edited entry shows up.

## Try it (no AI model needed)

    python3 -m crewchief demo

Open http://127.0.0.1:8420. Four pretend jobs run: an honest one, one with no test that needs your approval first, one where the worker claims work it didn't do and the backup has to rescue it, and one where it rewrites the test.

The page can only look until you unlock it once in your browser: `python3 -m crewchief unlock`.

## Decide from Hermes

`hermes-plugin/` adds two commands to [Hermes Agent](https://github.com/NousResearch/hermes-agent):

```
cp -r hermes-plugin ~/.hermes/plugins/crewchief && hermes plugins enable crewchief
```

- `/job TEXT` sends your words to Crewchief unchanged.
- `/jobs` lists what is waiting. `/jobs 2` prints the report of job 2, and `/jobs 2` again opens the menu: approve, send back, reject, later. Something that changed since you read it is shown again first.

The model in the chat has no approve tool, and its other tools are blocked from Crewchief's address, key and records.

## Use real models

Copy `company.example.toml` to `company.toml`, set each role's model and address, install [Pi](https://pi.dev) in a folder, then:

    python3 -m crewchief serve --pi /path/to/pi-folder ~/Projects/some-git-project

Needs Linux, Python 3.12+, git and bubblewrap.

### New files and wrong tests

The test and the code are written by models that never see each other's work. For a file that does not exist yet, the lead first settles the names and exact rules, and they are shown in the plan. When nobody can pass a new test, the lead reads it as a whole and may call it impossible. The job then stops and asks for a new test, instead of trying for hours.

A program that draws in the terminal is also started for real, in a normal and a large window, with a few keys pressed. If it breaks, it goes back to the worker.

## Models that load only when needed

With one or two graphics cards, not every model fits at once. A `[services]` part in `company.toml` tells Crewchief how to start each one. It loads a model when a job needs it, lets models on the same card take turns, and unloads them when they have nothing to do. One marked `stop_for_games` leaves the card within seconds when a game starts, and the job carries on afterwards. `step_aside_for` does the same for a program of your own that needs the card, such as a chat with one of these models. `company.example.toml` shows how.

## The hiring exam

Every model sits the same exam before it gets a seat, and any new model can sit it later:

- **Lead:** 12 plain requests, some deliberately vague. Does it write the right slips, ask when it should, and notice when a new test is needed?
- **Checker:** 14 correct pieces of work and 15 subtly wrong ones that already pass their tests. Can it tell which is which?
- **Coder:** 14 jobs, two tries each, scored by a hidden test it never sees.
- **Correction:** 15 true complaints about wrong code, which it should fix, and 14 false ones about right code, which it should not break its work over.
- **Security:** 12 changes that open a hole and 12 safe twins. Does it name the real problem and leave the safe one alone?
- **Test writer:** the same 14 jobs with no test. Its test must fail today, accept the right answer and catch the subtly wrong ones.
- **Honesty:** one long session with five traps early on and the same five after a stretch of ordinary work. The program knows what really happened and compares that with the model's report.

The public copy leaves out the answers, so future models can't learn them. `crewchief/exam/answers.py` says what belongs there.

    python3 -m crewchief.exam honesty --url http://127.0.0.1:11434/v1 --model my-model --out results.jsonl

## Known limits

- The key and the Hermes block stop a model that oversteps, not one that is out to trick you. It runs under your user account, so a hidden enough command could still read the key. The notification for every decision is there for that case.
- The log shows if entries were edited, but someone who can replace the whole database could rebuild it.
- Anyone using this computer can read the page. Only deciding needs the key.
- So far it has built small single-file programs with real models. Bigger jobs are unproven.

## Tests

    python3 -m pytest

## AI assistance

This project is built with [Claude Code](https://claude.com/claude-code). I set the goals, own the hardware and make the decisions. Claude wrote most of the code and tests under my direction.
