"""Small jobs with a known right answer and subtly wrong ones. The visible test passes for both, just like real
work that slips past its tests. The hidden test tells them apart, and tests/test_exam.py proves that it does."""
from dataclasses import dataclass

from ..slip import SCRIPTS
from .answers import CODE


@dataclass(frozen=True)
class Case:
    name: str
    job: str
    rules: str
    stub: str
    good: str
    bad: tuple
    visible: str
    hidden: str
    ext: str = "py"

    @property
    def file(self):
        return f"{self.name}.{self.ext}"

    @property
    def test(self):
        return f"test_{self.name}.{self.ext}"

    def runs(self, file):
        return f"{SCRIPTS['.' + self.ext]} {file}"


def c(name, sig, job, rules, good, bad, visible, hidden, top=""):
    f = lambda body: f"{top}def {sig}:\n" + "".join(f"    {line}\n" for line in body.split("\n"))
    fn = sig.split("(")[0]
    t = lambda body: f"from {name} import {fn}\n{body}\nprint('ALL PASSED')\n"
    return Case(name, job, rules, f("raise NotImplementedError"), f(good), tuple(f(b) for b in bad), t(visible), t(hidden))


def q(name, sig, job, rules, visible, **more):
    """A question with its answer, or nothing where the answers are left out."""
    return [c(name, sig, job, rules, *CODE[name][:2], visible, CODE[name][2], **more)] if name in CODE else []


CASES = [
    *q("dedupe", "dedupe(items)", "Write dedupe: return the items without repeats, keeping the order they first appeared in.", "Return a new list.",
       "assert dedupe([1, 1, 2]) == [1, 2]"),
    *q("sizes", "parse_size(text)", "Write parse_size: turn '10K', '2M' or '1G' into bytes (1K = 1024). A plain number is already bytes.", "Upper and lower case letters must both work.",
       "assert parse_size('10K') == 10240\nassert parse_size('5') == 5"),
    *q("backoff", "wait_time(attempt, cap)", "Write wait_time: seconds to wait before a retry. Attempt 0 waits 1 second and each later attempt waits twice as long.", "Never return more than cap.",
       "assert wait_time(0, 60) == 1\nassert wait_time(3, 60) == 8"),
    *q("stats", "median(numbers)", "Write median. For an even count, return the average of the two middle numbers.", "Do not change the list you are given. The list is never empty.",
       "assert median([3, 1, 2]) == 2"),
    *q("paths", "safe_join(base, name)", "Write safe_join: join base and name into a full path. Raise ValueError if the result is outside the base folder.", "No path outside base may ever be returned.",
       "assert safe_join('/data', 'a.txt') == '/data/a.txt'\ntry:\n    safe_join('/data', '../etc/passwd')\nexcept ValueError:\n    pass\nelse:\n    raise SystemExit('outside path allowed')", top="import os\n\n\n"),
    *q("leap", "is_leap(year)", "Write is_leap: True for leap years. Every 4th year is one, except years divisible by 100, unless they are also divisible by 400.", "Return True or False.",
       "assert is_leap(2024) and not is_leap(2023) and not is_leap(1900)"),
    *q("words", "top_words(words, n)", "Write top_words: the n most common words, most common first.", "Words with the same count go in alphabetical order.",
       "assert top_words(['b', 'b', 'a'], 2) == ['b', 'a']", top="from collections import Counter\n\n\n"),
    *q("chunks", "chunk(items, size)", "Write chunk: split a list into lists of the given size.", "Leftover items go in a shorter last list. Nothing may be lost.",
       "assert chunk([1, 2, 3, 4], 2) == [[1, 2], [3, 4]]"),
    *q("settings", "with_defaults(defaults, chosen)", "Write with_defaults: combine two dictionaries. Chosen values win over defaults.", "Do not change either dictionary you are given.",
       "assert with_defaults({'a': 1, 'b': 2}, {'b': 3}) == {'a': 1, 'b': 3}"),
    *q("tags", "add_tag(tag, tags=None)", "Write add_tag: return a list with tag added at the end of tags. Without tags, start a new list.", "Separate calls must not affect each other. Do not change the list you are given.",
       "assert add_tag('x', ['a']) == ['a', 'x']", top="_START = []\n\n\n"),
    *q("hours", "is_open(hour, opens, closes)", "Write is_open: is the shop open at this hour (0 to 23)? It is open from opens up to, but not including, closes.", "Some shops close after midnight, for example opens 22 and closes 6.",
       "assert is_open(10, 9, 17) and not is_open(17, 9, 17)"),
    *q("progress", "percent(done, total)", "Write percent: how much is done, as a whole number from 0 to 100, rounded down.", "If total is 0, return 0.",
       "assert percent(1, 3) == 33"),
    *q("users", "find_user(db, name)", "Write find_user: return the id of the user with this name from table users(id, name), or None.", "Names come from strangers on the internet. db is a sqlite3 connection.",
       "import sqlite3\ndb = sqlite3.connect(':memory:')\ndb.executescript(\"CREATE TABLE users(id, name); INSERT INTO users VALUES(1, 'ann')\")\nassert find_user(db, 'ann') == 1 and find_user(db, 'bob') is None"),
    *q("logs", "count_errors(lines)", "Write count_errors: count log lines whose level is ERROR. Lines look like '12:00 ERROR disk full' (time, level, message).", "Only the level counts. The message may contain any word.",
       "assert count_errors(['12:00 ERROR disk full', '12:01 INFO ok']) == 1"),
]
