"""New files: names and rules are settled first, and a test nobody can pass is looked at as a whole."""
import json
import re

import pytest

from crewchief import demo, practice, testing
from crewchief.company import Company
from crewchief.contract import TITLE, read_names
from crewchief.intake import draft
from crewchief.runner import Result
from crewchief.slip import BadSlip, parse
from crewchief.store import Store
from crewchief.workspace import Workspace
from tests.test_engine import repo  # noqa: F401  (fixture)
from tests.test_testing import GOOD, JOB, crew, practised_by_two, start

NAMES = '# main() is not tested.\nclass Till:\n    """total: int, 0 at the start."""\n    def __init__(self): ...\n    def add(self, cents):\n        """Adds cents to total."""\n        ...'
NEW = {"worker": "coder", "files": ["till.py"], "change": "Make a till", "rules": "Only that", "check": "python3 test_till.py", "new_test": "test_till.py"}


def plan(names, files=("till.py",)):
    seen = []

    def run(role, prompt, workdir, timeout, system=""):
        seen.append((role.name, system, prompt))
        if role.name != "lead":
            return Result(True, "VERDICT: PASS", 0.1)
        if "Settle the names" in prompt:
            return Result(True, f"```python\n{names}\n```", 0.1)
        if "Write the slip for job" not in prompt:
            return Result(True, json.dumps([{"part": list(files), "job": "Make a till", "after": []}]), 0.1)
        return Result(True, json.dumps({**NEW, "files": list(files)}), 0.1)
    kind, slips = draft(run, Company.load("company.example.toml"), Store(), demo.project(), "Make a till", {"coder"})
    return kind, slips, seen


def test_names_for_a_new_file_are_settled_before_anyone_starts():
    kind, slips, _ = plan(NAMES)
    assert kind == "draft" and TITLE in slips[0]["rules"] and "def add(self, cents)" in slips[0]["rules"] and not slips[0]["doubt"]
    assert "What works today" not in slips[0]["rules"], "nothing works yet in a file that does not exist"
    parse(slips[0], {"coder"})


def test_a_file_that_exists_needs_no_names():
    _, slips, seen = plan(NAMES, ("pages.py",))
    assert TITLE not in slips[0]["rules"] and "What works today must keep working" in slips[0]["rules"]
    assert not [1 for _, _, p in seen if "Settle the names" in p]


def test_a_plan_without_usable_names_still_comes_but_says_so():
    kind, slips, _ = plan("def add(a):\n    return a")
    assert kind == "draft" and TITLE not in slips[0]["rules"] and "Nobody settled the names" in slips[0]["doubt"]


@pytest.mark.parametrize("bad,why", [
    ("x = 1", "no class or function"), ("def f(:", "not valid"), ("def f(a):\n    '''Doubles.'''\n    return a * 2", "already contains code"),
    ("def f(a): ...", "no docstring"), ("# " + "x" * 7000 + "\ndef f():\n    '''F.'''", "characters long")])
def test_names_that_do_not_help_are_refused(bad, why):
    with pytest.raises(BadSlip, match=why):
        read_names(f"```python\n{bad}\n```")
    with pytest.raises(BadSlip, match="no code block"):
        read_names("I would call it Till")


def test_repeated_asserts_go_but_not_the_ones_that_do_something():
    said = b"assert a == 1\nassert a == 1\nassert next(i) == 1\nassert next(i) == 1\nassert a == 2\nassert a == 1\n"
    assert testing.without_repeats(said) == b"assert a == 1\nassert next(i) == 1\nassert next(i) == 1\nassert a == 2\nassert a == 1\n"
    assert testing.without_repeats(b"assert (") == b"assert ("


def test_a_broken_start_is_one_problem_and_still_fails_everything(repo):  # noqa: F811
    slip, ws = parse(JOB, {"coder"}), Workspace(repo)
    test = b"from maths import double\ngame = double()\nassert game == 1\ngame.x = 2\nassert game.x\ntwo = game\nassert two == 3\nassert double(5) == 11\n"
    try:
        found = practice.problems(ws, slip, {"maths.py": b"def double(n):\n    return n * 2\n"}, test)
    finally:
        ws.close()
    assert [p["line"] for p in found] == [2, 8] and found[0]["hides"] == 3, "the lines in between fail only because line 2 did"
    assert practice.share(found, test) == 1.0


def test_a_test_nobody_passes_is_read_as_a_whole_before_any_vote(repo):  # noqa: F811
    odd = "from maths import double\nassert double(5) == 10\nassert double(5) == 11\nprint('ALL PASSED')\n"
    base = crew(odd)

    def run(role, prompt, workdir, timeout):
        r = base(role, prompt, workdir, timeout)
        return Result(True, "Lines 2 and 3 cannot both be true.\nVERDICT: FAIL", 0.1) if role.name == "lead" and "as a WHOLE" in prompt else r
    e, tid, state = start(repo, run)
    ev = e.store.events(tid)
    assert state == "needs_director" and "no ordinary correct program could pass it" in json.dumps(ev[-1]["detail"]["problems"])
    assert not [x for x in ev if x["kind"] == "settled"]


def test_an_unclear_answer_about_the_whole_test_stops_nothing(repo):  # noqa: F811
    e, tid, state = start(repo, crew("from maths import double\nassert double(5) == 10\nassert double(0) == 0\nprint('ALL PASSED')\n"))
    assert state == "needs_test" and not [x for x in e.store.events(tid) if x["actor"] == "lead"], "someone passed it, so nobody has to ask"


def test_a_job_without_names_gets_them_before_its_test_is_written(repo):  # noqa: F811
    asked, job = [], {**JOB, "files": ["till.py"], "rules": "Change only till.py. What works today must keep working."}

    def run(role, prompt, workdir, timeout):
        asked.append((role.name, prompt))
        if role.name == "lead" and "Settle the names" in prompt:
            return Result(True, "def add(a): return a" if len(asked) == 1 else f"```python\n{NAMES}\n```", 0.1)
        if role.name == "test_writer":
            (workdir / "test_new.py").write_text("from till import Till\nt = Till()\nassert t.total == 0\nt.add(5)\nassert t.total == 5\nprint('ALL PASSED')\n")
        return Result(True, "FILE: till.py\n```python\nclass Till:\n    total = 0\n    def add(self, cents):\n        self.total += cents\n```" if role.name == "coder" else "VERDICT: PASS", 0.1)
    e, tid, state = start(repo, run, job)
    rules = e.store.task(tid)["slip"]["rules"]
    assert state == "needs_test" and TITLE in rules and "What works today" not in rules and e.store.verify() is None
    assert [n for n, _ in asked[:4]] == ["lead", "lead", "checker", "test_writer"] and "turned down: there was no code block" in asked[1][1]
    assert all("def add(self, cents)" in p for n, p in asked[3:] if n in ("test_writer", "coder"))


def test_after_one_failed_try_someone_asks_whether_the_test_is_wrong(repo):  # noqa: F811
    tries = []
    base = crew("from maths import double\nassert double(5) == 10\nassert double(0) == 0\nprint('ALL PASSED')\n")
    e, tid, state = start(repo, base)
    commit = e.store.events(tid)[-1]["detail"]["commit"]
    e.store.move(tid, "needs_test", commit=commit)      # without the practice work, so the real worker has to start

    def run(role, prompt, workdir, timeout):
        if role.name == "coder":
            tries.append(1)
            (workdir / "maths.py").write_text("def double(x):\n    return x + 3\n")
        return Result(True, "Impossible.\nVERDICT: FAIL" if role.name == "lead" else "Done", 0.1)
    e.runner = run
    e.store.log(tid, "you", "test_approved", {"commit": commit})
    e.store.move(tid, "queued")
    assert e.run(tid) == "needs_director" and len(tries) == 1
    assert e.store.events(tid)[-1]["detail"]["bad_test"]


def test_the_names_are_read_once_by_someone_else():
    from crewchief.contract import settle
    asked, slip = [], {"change": "Make a till", "rules": "Only that"}

    def ask(prompt):
        asked.append(prompt)
        return f"```python\n{NAMES}\n```"
    checks = []
    assert settle(ask, lambda p: checks.append(p) or "add says two things.\nVERDICT: FAIL", "", "till.py", slip) == NAMES
    assert len(asked) == 2 and "add says two things" in asked[1] and "YOUR LAST ANSWER" in asked[1] and len(checks) == 1
    asked.clear()
    assert settle(ask, lambda p: None, "", "till.py", slip) == NAMES and len(asked) == 1, "no answer from the reader stops nothing"
    with pytest.raises(BadSlip):
        settle(lambda p: None, lambda p: "", "", "till.py", slip)


def test_a_note_from_the_person_also_corrects_the_settled_names(repo):  # noqa: F811
    from crewchief.contract import split
    asked, job = [], {**JOB, "files": ["till.py"], "rules": f"Change only till.py.\n\n{TITLE} in till.py:\n{NAMES}"}

    def run(role, prompt, workdir, timeout):
        asked.append((role.name, prompt))
        if role.name == "lead" and "Settle the names" in prompt:
            return Result(True, f"```python\n{NAMES.replace('Adds cents', 'Adds twice the cents')}\n```", 0.1)
        if role.name == "test_writer":
            (workdir / "test_new.py").write_text("from till import Till\nt = Till()\nassert t.total == 0\nt.add(5)\nassert t.total == 5\nprint('ALL PASSED')\n" + f"# {len(asked)}\n")      # the same test again would be refused
        return Result(True, "FILE: till.py\n```python\nclass Till:\n    total = 0\n    def add(self, cents):\n        self.total += cents\n```" if role.name == "coder" else "VERDICT: PASS", 0.1)
    e, tid, state = start(repo, run, job)
    assert state == "needs_test" and not [p for n, p in asked if n == "lead"], "the plan had already settled them"
    e.store.log(tid, "you", "test_redo", {"note": "It counts wrong"})
    e.store.move(tid, "queued")
    assert e.run(tid) == "needs_test"
    first = next(p for n, p in asked if n == "lead")
    assert "It counts wrong" in first and "THEY WERE SETTLED BEFORE" in first and first.count("class Till:") == 2      # the example and the old one
    rules = e.store.task(tid)["slip"]["rules"]
    assert rules.count(TITLE) == 1 and "Adds twice the cents" in rules and split(rules)[0] == "Change only till.py."


def test_a_test_the_person_turned_down_cannot_win_again(repo):  # noqa: F811
    """The old test is often the easiest to pass, because it leaves out the very thing the person missed."""
    old, new = "from maths import double\nassert double(5) == 10\nprint('ALL PASSED')\n", "from maths import double\nassert double(5) == 10\nassert double(3) == 7\nprint('ALL PASSED')\n"
    drafts, prompts = [old] * 3 + [new] * 3, []
    e, _ = practised_by_two(old, GOOD, GOOD)
    inner = e.runner

    def run(role, prompt, *a):
        if role.name != "test_writer":
            return inner(role, prompt, *a)
        prompts.append(prompt)
        return Result(True, f"```python\n{drafts.pop(0) if drafts else new}```", 0.1)
    e.runner, e.co.limits["test_drafts"] = run, 3
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test"
    e.store.log(tid, "you", "test_redo", {"note": "Three is missing"})
    e.store.move(tid, "queued")
    e.run(tid)
    picked = [x["detail"] for x in e.store.events(tid) if x["kind"] == "picked"]
    assert picked[0]["of"] == 3 and picked[1]["of"] == 3, "the old one is not in the race"
    assert "Three is missing" in prompts[3] and "YOUR LAST TEST" in prompts[3], "but the writer still sees it"


def test_a_test_the_checker_turned_down_cannot_win_again(repo):  # noqa: F811
    """Somebody's practice work can share the test's mistake. Then the faulty test scored best every time, round after round."""
    bad, good = ("from maths import double\nassert double(5) == 10\nassert double(0) == 0\nassert double(4) == %d\nprint('ALL PASSED')\n" % n for n in (9, 8))
    drafts, prompts = [bad] * 3 + [good] * 3, []
    e, _ = practised_by_two(bad, "def double(x):\n    return {4: 9, 0: 1}.get(x, x * 2)\n", GOOD)      # every case is passed by someone, no work passes them all
    inner, said = e.runner, []

    def run(role, prompt, *a):
        if role.name == "test_writer":
            prompts.append(prompt)
            return Result(True, f"```python\n{drafts.pop(0) if drafts else good}```", 0.1)
        if "Review this new test" in prompt:
            said.append("== 9" in prompt)
            return Result(True, "Four doubled is 8.\nVERDICT: " + ("FAIL" if said[-1] else "PASS"), 0.1)
        return inner(role, prompt, *a)
    e.runner, e.co.limits["test_drafts"] = run, 3
    e.run(e.submit(repo, JOB))
    picked = [x["detail"]["of"] for x in e.store.events(1) if x["kind"] == "picked"]
    assert said[0] and "turned the test down" in prompts[3] and picked[:2] == [3, 3], "the faulty one is not in the race"
    last = e.store.events(1)[-1]
    assert last["kind"] == "state:needs_test" and "double(4) == 8" in last["detail"]["diff"]


def test_trouble_with_an_older_test_is_forgotten_after_a_new_one(repo):  # noqa: F811
    """Otherwise the work that already passes the new test is thrown away, and the worker hears about faults in a test that is gone."""
    r = crew("from maths import double\nassert double(5) == 10\nassert double(0) == 0\nprint('ALL PASSED')\n")
    e, tid, state = start(repo, r)
    made = e.store.events(tid)[-1]["detail"]
    e.store.move(tid, "needs_director", problems=["the old test was odd"])
    e.store.log(tid, "you", "sent_back", {"note": ""})
    e.store.move(tid, "needs_test", **made)
    n = len(r.calls)
    e.store.log(tid, "you", "test_approved", {"commit": made["commit"]})
    e.store.move(tid, "queued")
    assert e.run(tid) == "needs_approval"
    assert "practice_used" in [x["kind"] for x in e.store.events(tid)] and not [c for c in r.calls[n:] if c[0] == "coder"]


def test_a_small_job_gets_little_thought_first_and_more_after_a_failure(repo):  # noqa: F811
    from crewchief.engine import Engine
    from tests.test_engine import SLIP, company
    levels, co = [], company()
    co.roles["coder"] = co.roles["coder"].__class__(**{**co.roles["coder"].__dict__, "one_answer": True, "thinking": "high", "first_try": "low"})

    def run(role, prompt, workdir, timeout):
        if role.name != "coder":
            return Result(True, "VERDICT: PASS", 0.1)
        levels.append(role.thinking)
        return Result(True, f"```python\n{GOOD if len(levels) > 1 else GOOD.replace('* 2', '* 3')}```", 0.1)
    e = Engine(co, Store(), run)
    assert e.run(e.submit(repo, SLIP)) == "needs_approval" and levels == ["low", "high"]
