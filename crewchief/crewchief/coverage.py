"""Which rules does a new test forget? Asked for one overall verdict, a small model says the test looks thorough.
Asked to pair every rule with the assert that checks it, it notices the ones left over."""
import re

UNTESTABLE = re.compile(r"\b(only|do not|don't|never|not) (edit|change|touch|modify|implement|add|create)\b|\bmay (only )?(be )?(edit|change)|\bstandard library\b|\bdependenc", re.I)


def prompt(slip, test):
    return ("Below are a job and the test written for it. List every separate thing the job and its rules say the code must do. "
            "For each one, find the assert in the test that would fail if the code did not do it.\n\n"
            f"JOB: {slip.change}\nRULES: {slip.rules}\n\nTHE TEST:\n{test[:12000]}\n\n"
            "Answer with one line for each thing, and nothing else, in this form:\n"
            "<what the code must do> => <the assert that checks it, copied from the test>\n"
            "If no assert checks it, write:\n<what the code must do> => NONE\n"
            "Leave out things a test cannot check, such as which files may be edited, how the code is written inside, or that no other tools are used.")


def forgotten(said):
    found = re.findall(r"^[\s\-*\d.)]*(.+?)\s*=>\s*`?NONE\b", said or "", re.M)
    return [x.strip("`* ")[:200] for x in found if not UNTESTABLE.search(x)][:6]


def tell_writer(rules):
    return ("a reviewer found no assert for these. Add one for each that the job really asks for and that a test can check. Ignore the others, and keep the asserts you have:\n" +
            "\n".join(f"- {r}" for r in rules))
