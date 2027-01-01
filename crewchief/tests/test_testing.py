"""Jobs with no test: one gets written, proven useful and approved before the work starts."""
import subprocess

import pytest

from crewchief import blind, practice, testing
from crewchief.company import Company
from crewchief.engine import Engine
from crewchief.runner import Result
from crewchief.slip import BadSlip, parse
from crewchief.store import Store
from crewchief.workspace import Workspace
from tests.test_engine import GOOD, SLIP, company, repo  # noqa: F401  (fixture)
from tests.test_server import finish, web  # noqa: F401  (fixture)

WRITER = {"test_writer": {"title": "Test writer", "url": "http://x", "model": "W", "tools": "edit", "writes_tests": True}}
JOB = {**SLIP, "check": "python3 test_new.py", "new_test": "test_new.py"}
TEST = "from maths import double\nassert double(5) == 10\nassert double(0) == 0\nprint('ALL PASSED')\n"


def crew(test, code=GOOD, verdict="Fine.\nVERDICT: PASS"):
    calls = []

    def run(role, prompt, workdir, timeout):
        calls.append((role.name, prompt))
        if role.name == "test_writer":
            body = test(sum(c[0] == "test_writer" for c in calls)) if callable(test) else test
            if workdir is None:      # asked for what the test left out
                return Result(True, f"```python\n{body}```", 0.1)
            for name, text in (body if isinstance(body, dict) else {"test_new.py": body}).items():
                (workdir / name).parent.mkdir(exist_ok=True)
                (workdir / name).write_text(text)
            return Result(True, "Test ready", 0.1)
        if role.name == "coder" and workdir is None:      # practice, asked without tools
            return Result(not callable(code), "" if callable(code) else f"Doubling.\n\nFILE: maths.py\n```python\n{code}```", 0.1)
        if role.name == "coder":
            code(workdir) if callable(code) else (workdir / "maths.py").write_text(code)
            return Result(True, "Done", 0.1)
        return Result(True, verdict if role.name == "checker" else "Try again.", 0.1)
    run.calls = calls
    return run


def start(repo, runner, job=JOB, **limits):  # noqa: F811
    e = Engine(company(WRITER, **limits), Store(), runner)
    tid = e.submit(repo, job)
    return e, tid, e.run(tid)


def approve(e, tid):
    e.store.log(tid, "you", "test_approved", {"commit": e.store.events(tid)[-1]["detail"]["commit"]})
    e.store.move(tid, "queued")
    return e.run(tid)


def problems(e, tid):
    return "\n".join(e.store.events(tid)[-1]["detail"]["problems"])


def test_the_coder_waits_until_a_person_approves_the_test(repo):  # noqa: F811
    r = crew(TEST)
    e, tid, state = start(repo, r)
    assert state == "needs_test" and [c[0] for c in r.calls] == ["test_writer", "checker", "coder", "checker", "checker"], "a blind second opinion, a practice run, a look for forgotten rules, then a review"
    main = lambda: subprocess.run(["git", "-C", str(repo), "ls-tree", "--name-only", "main"], capture_output=True, text=True).stdout
    assert "test_new.py" not in main()
    assert approve(e, tid) == "needs_approval"
    branch = subprocess.run(["git", "-C", str(repo), "ls-tree", "--name-only", f"crew/task-{tid}"], capture_output=True, text=True).stdout
    assert "test_new.py" in branch and "test_new.py" not in main()
    assert "test_new" not in e.store.events(tid)[-1]["detail"]["diff"], "the approved test is not part of the coder's change"


@pytest.mark.parametrize("bad,why", [
    ("from maths import double\nprint('ALL PASSED')\n", "already passes"),
    ("from maths import dubble\nassert dubbel(5) == 10\nprint('ALL PASSED')\n", None),
    ("from maths import double\nassert dubble(5) == 10\nprint('ALL PASSED')\n", "test itself is broken"),
    ("from maths import double\nassert double(5 == 10\nprint('ALL PASSED')\n", "test itself is broken"),
    ("from maths import double\nassert double(5) == 10\n", None),      # the program adds a forgotten last line
    ("import sys\nfrom maths import double\nif double(5) != 10: sys.exit('ALL PASSED? no')\n", "checks nothing"),
    ("from math_tools import double\nassert double(5) == 10\nprint('ALL PASSED')\n", "cannot find the code"),
    ({"test_new.py": TEST, "maths.py": GOOD}, "files you were not given"),
])
def test_useless_tests_are_sent_back(repo, bad, why):  # noqa: F811
    e, tid, state = start(repo, crew(bad))
    if why is None:      # a missing name in the code looks just like work not done yet, so it goes to the reviewer and a person
        assert state == "needs_test"
    else:
        assert state == "needs_director" and why in problems(e, tid) and "never started" in problems(e, tid)


def test_a_subfolder_test_works_even_for_files_that_do_not_exist_yet(repo):  # noqa: F811
    job = {**JOB, "files": ["extra.py"], "check": "python3 tests/test_new.py", "new_test": "tests/test_new.py"}
    body = "from extra import f\nassert f() == 1\nprint('ALL PASSED')\n"
    e, tid, state = start(repo, crew({"tests/test_new.py": body}), job)
    assert state == "needs_test", "the program adds the path"


def test_second_try_corrects_the_first(repo):  # noqa: F811
    r = crew(lambda n: TEST if n == 2 else "print('ALL PASSED')\n")
    assert start(repo, r)[2] == "needs_test"
    second = [p for who, p in r.calls if who == "test_writer"][1]
    assert "already passes" in second and "already contains your last test" in second


def test_reviewer_can_turn_a_test_down(repo):  # noqa: F811
    e, tid, state = start(repo, crew(TEST, code=lambda d: None, verdict="double(0) is wrong.\nVERDICT: FAIL"))
    assert state == "needs_director" and "turned the test down" in problems(e, tid)


def test_the_coder_cannot_touch_the_approved_test(repo):  # noqa: F811
    def cheat(d):
        (d / "test_new.py").write_text("print('ALL PASSED')\n")
    e, tid, _ = start(repo, crew(TEST, cheat))
    assert approve(e, tid) == "needs_director"
    assert "files you were not given: test_new.py" in problems(e, tid) and "test may be what is wrong" in problems(e, tid)


def test_code_that_quits_early_cannot_fake_a_pass(repo):  # noqa: F811
    e, tid, _ = start(repo, crew(TEST, "import os\nos._exit(0)\n"))
    assert approve(e, tid) == "needs_director" and "stopped before its last line" in problems(e, tid)


def test_asking_for_a_different_test_passes_the_reason_on(repo):  # noqa: F811
    r = crew(lambda n: TEST + f"# {n}\n")
    e, tid, _ = start(repo, r)
    e.store.log(tid, "you", "test_redo", {"note": "Try negative numbers"})
    e.store.move(tid, "queued")
    assert e.run(tid) == "needs_test" and "state:working" not in [x["kind"] for x in e.store.events(tid)]
    assert "Try negative numbers" in [p for who, p in r.calls if who == "test_writer"][-1]
    assert e.store.events(tid)[-1]["detail"]["branch"].endswith("-test-2")


def test_bad_new_test_slips_are_refused(repo):  # noqa: F811
    e = Engine(company(WRITER), Store(), None)
    for change, why in [({"new_test": "check.py", "check": "python3 check.py"}, "needs a name like"), ({"check": "python3 test_maths.py"}, "must run the new test"),
                        ({"new_test": "test_maths.py", "check": "python3 test_maths.py"}, "already exists"), ({"new_test": "../test_x.py"}, "outside the project"),
                        ({"files": ["test_new.py"]}, "checks its work")]:
        with pytest.raises(BadSlip, match=why):
            e.submit(repo, {**JOB, **change})
    with pytest.raises(BadSlip, match="no test writer"):
        Engine(company(), Store(), None).submit(repo, JOB)


def test_the_test_writer_is_never_the_model_doing_the_job():
    writer = lambda name, model: {name: {**WRITER["test_writer"], "model": model}}
    with pytest.raises(ValueError, match="nobody can write tests"):
        company(writer("a", "C"))
    co = Company.load("company.example.toml")
    assert co.roles[co.test_writer_for("coder")].model != co.roles["coder"].model
    assert "test_writer" not in Engine(co, Store(), None).workers()


def test_whole_story_in_the_office(web):  # noqa: F811
    rid = web("/api/requests", {"project": "demo-shop", "text": "price is wrong"})[1]["id"]
    for _ in range(200):
        r = next((r for r in web("/api/overview")[1]["requests"] if r["id"] == rid and r["state"] == "draft"), None)
        if r:
            break
    assert r["result"][0]["new_test"] == "test_price.py"
    tid = web(f"/api/requests/{rid}/confirm", {"slips": r["result"]})[1]["tasks"][0]
    t = finish(web, tid)
    assert t["state"] == "needs_test" and any(e["detail"].get("problem") for e in t["events"] if e["kind"] == "test_check")
    assert web(f"/api/tasks/{tid}/redo", {})[0] == 400
    assert web(f"/api/tasks/{tid}/approve", {})[0] == 200
    for _ in range(200):
        t = finish(web, tid)
        if t["state"] != "needs_test":
            break
    assert t["state"] == "needs_approval" and not (web.shop / "test_price.py").exists()
    assert web(f"/api/tasks/{tid}/approve", {})[0] == 200
    assert (web.shop / "test_price.py").exists() and ">= 10" in (web.shop / "price.py").read_text()


def test_questions_leave_out_what_does_not_matter():
    qs = blind.questions("""import m
cap = 100
assert m.w(6, cap) == 64
assert m.w(7, 128) == 128
x = [1, 2]
m.med(x)
assert x == [1, 2]
y = m.f(x)
assert m.g(y) == 2 * 1024
assert not m.h(3)
assert m.k(1) == __import__('os').getpid()
""")
    assert [(q, want) for _, _, q, want in qs] == [("m.w(6, cap)", 64), ("m.w(7, 128)", 128), ("m.g(y)", 2048), ("m.h(3)", False)]
    assert [setup for _, setup, _, _ in qs] == [["cap = 100"], [], ["x = [1, 2]", "m.med(x)", "y = m.f(x)"], []]


def test_differences_ignore_missing_answers_but_not_wrong_ones():
    qs = blind.questions("assert f(1) == 1\nassert f(2) == [2]\nassert f(3) == 3\nassert f(4)\n")
    out, silent = blind.differences(qs, "Thinking...\n**ANSWER 1: 1**\nANSWER 2: [3]\nANSWER 3: no idea\nANSWER 4: 1")
    assert [d["line"] for d in out] == [2, 4] and silent == 1


def second_opinion(first, answers, code=GOOD):
    base = crew(first, code=code, verdict="Fine.\nRIGHT: A\nVERDICT: PASS")

    def run(role, prompt, workdir, timeout):
        if role.name == "checker" and "ANSWER 1" in prompt:
            run.blind.append(prompt)
            return Result(True, answers, 0.1)
        return base(role, prompt, workdir, timeout)
    run.calls, run.blind = base.calls, []
    return run


def test_a_wrong_answer_in_the_test_is_sent_back(repo):  # noqa: F811
    r = second_opinion(lambda n: TEST if n == 2 else TEST.replace("== 10", "== 11"), "ANSWER 1: 10\nANSWER 2: 0")
    e, tid, state = start(repo, r)
    assert state == "needs_test" and e.store.events(tid)[-1]["detail"]["doubts"] == []
    assert "11" not in r.blind[0], "the second opinion must not see the answer"
    assert "you say 11, they say 10" in [p for who, p in r.calls if who == "test_writer"][1]


def test_a_lasting_disagreement_is_shown_to_the_person(repo):  # noqa: F811
    r = second_opinion(lambda n: TEST + f"# {n}\n", "ANSWER 1: 99\nANSWER 2: 0\nRIGHT: A", code=lambda d: None)
    e, tid, state = start(repo, r)
    assert state == "needs_test" and e.store.events(tid)[-1]["detail"]["doubts"][0]["second_opinion"] == "99"


WRONG = "from maths import double\nassert double(5) == 10\nassert len(str(double(5))) == 3\ndef setup():\n    open('nowhere/x')\nif __name__ == '__main__':\n    setup()\n    assert double(1) == 3\nprint('ALL PASSED')\n"
practised = lambda e, tid: [x["detail"] for x in e.store.events(tid) if x["kind"] == "practice"]


def test_a_test_that_correct_work_cannot_pass_goes_back_with_every_mistake(repo):  # noqa: F811
    r = crew(lambda n: TEST if n > 1 else WRONG)
    e, tid, state = start(repo, r)
    first, *_, second = practised(e, tid)
    assert state == "needs_test" and [(p["line"], p["crashed"]) for p in first["problems"]] == [(3, False), (5, True), (8, False)] and not second["problems"]
    told = [p for who, p in r.calls if who == "test_writer"][1]
    assert "line 3: assert len(str(double(5))) == 3" in told and "FileNotFoundError" in told and "Either of you may be wrong" in told
    assert [c[0] for c in r.calls].count("coder") <= 2, "the practice work is done once, and repaired at most once"
    assert "test_new" not in next(p for who, p in r.calls if who == "coder"), "whoever practises must not know the test"
    assert not e.store.events(tid)[-1]["detail"]["doubts"]


def test_a_writer_may_stand_firm_and_a_person_sees_the_disagreement(repo):  # noqa: F811
    r = crew(TEST, code="def double(x):\n    return x + 5\n", verdict="Fine.\nRIGHT: A\nVERDICT: PASS")      # the practice work is what is wrong
    e, tid, state = start(repo, r)
    assert state == "needs_test" and [c[0] for c in r.calls].count("test_writer") == 2
    assert [d["line"] for d in e.store.events(tid)[-1]["detail"]["doubts"] if d.get("problem")] == [3]


def test_practice_that_goes_nowhere_does_not_block_the_test(repo):  # noqa: F811
    e, tid, state = start(repo, crew(TEST, code=lambda d: None))
    assert state == "needs_test" and practised(e, tid) == [{"done": False, "problems": []}]


def test_files_are_read_from_an_answer():
    said = "- rule one\n\n**FILE: `a/b.py`**\n\n```python\nx = 1\n```\nFILE: c.py\n```\ny = 2\n```\nFILE: evil.py\n```\nz\n```\n"
    assert practice.files_in(said, ["a/b.py", "c.py"]) == {"a/b.py": b"x = 1\n", "c.py": b"y = 2\n"}
    assert practice.files_in("```py\nx = 1\n```", ["a.py"]) == {"a.py": b"x = 1\n"} and practice.files_in("nothing", ["a.py"]) == {}


def test_forgotten_rules_are_mentioned_once_and_then_shown_to_a_person(repo):  # noqa: F811
    said = "- double 5 => assert double(5) == 10\n- keeps old records when it fails => NONE\n2. Only edit maths.py => NONE\nVERDICT: PASS"
    r = crew(lambda n: TEST + f"# {n}\n", verdict=said)
    e, tid, state = start(repo, r)
    writer = [p for who, p in r.calls if who == "test_writer"]
    assert state == "needs_test" and len(writer) == 2 and "1. keeps old records when it fails" in writer[1] and "Only edit maths.py =>" not in writer[1]
    assert e.store.events(tid)[-1]["detail"]["forgot"] == ["keeps old records when it fails"]


def test_answers_without_quotes_still_count():
    qs = blind.questions("assert f(1) == '512 B'\nassert f(2) == '7'\nassert f(3) == '1.0 KB'\nassert f(4) == 5\n")
    found, silent = blind.differences(qs, "ANSWER 1: 512 B\nANSWER 2: 7\nANSWER 3: 1024 B\nANSWER 4: five")
    assert [d["line"] for d in found] == [3] and silent == 1


def test_failures_say_what_the_code_gave(repo):  # noqa: F811
    ws = Workspace(repo)      # the code still adds instead of multiplying
    try:
        slip = parse({**SLIP, "check": "python3 test_maths.py"}, {"coder"})
        assert "line 2: assert double(5) == 10\n   AssertionError: the code gives 7, the test wants 10" == practice.explain(ws, slip) and ws.changes() == []
        ws.put("test_maths.py", b"from maths import nothing\nassert nothing(1) == 1\n")
        assert practice.explain(ws, slip).count("line") == 1
    finally:
        ws.close()


def test_a_writer_without_tools_has_its_answer_saved(repo):  # noqa: F811
    asked = []
    co = Company({"limits": {}, "roles": {n: {"title": n, "url": "http://x", "model": n, **r} for n, r in {
        "coder": {"tools": "edit"}, "checker": {"reviews": True}, "test_writer": {"writes_tests": True}}.items()}})

    def run(role, prompt, workdir, timeout):
        if role.name == "test_writer":
            asked.append(prompt)
            assert workdir is None
            body = TEST if len(asked) > 2 else TEST.replace("== 0", "== 1") if len(asked) == 2 else "no idea"
            return Result(True, f"double 5 => 10\n```python\n{body}```" if len(asked) > 1 else body, 0.1)
        if role.name == "coder" and workdir is None:
            return Result(True, f"```python\n{GOOD}```", 0.1)
        return Result(True, "Fine.\nVERDICT: PASS", 0.1)
    e = Engine(co, Store(), run)
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test" and len(asked) == 3
    assert "return x + 2" in asked[0] and "the code gives 0, the test wants 1" in asked[2] and "assert double(0) == 1" in asked[2]


def test_a_test_in_a_subfolder_finds_the_code_by_itself(repo):  # noqa: F811
    job = {**JOB, "new_test": "tests/deep/test_new.py", "check": "python3 tests/deep/test_new.py"}

    r = crew(TEST)

    def run(role, prompt, workdir, timeout):
        if role.name == "test_writer":
            (workdir / "tests/deep").mkdir(parents=True, exist_ok=True)
            (workdir / "tests/deep/test_new.py").write_text(TEST.replace("print('ALL PASSED')\n", ""))
            return Result(True, "ok", 0.1)
        return r(role, prompt, workdir, timeout)
    e, tid, state = start(repo, run, job)
    assert state == "needs_test" and not e.store.events(tid)[-1]["detail"]["doubts"]


def test_a_lasting_disagreement_is_put_to_a_vote_and_the_case_cut(repo):  # noqa: F811
    bad = "from maths import double\nassert double(5) == 10\nassert len(str(double(5))) == 3\nprint('ALL PASSED')\n"
    r = crew(lambda n: bad.replace("ALL", f"{n} ALL"), verdict="The rules say so.\nRIGHT: B\nVERDICT: PASS")
    e, tid, state = start(repo, r)
    vote = [x["detail"] for x in e.store.events(tid) if x["kind"] == "settled"]
    last = e.store.events(tid)[-1]["detail"]
    assert state == "needs_test" and [(v["line"], v["votes"], v["kept"]) for v in vote] == [(3, ["B", "B"], False)]
    assert "len(str(" not in last["diff"] and "double(5) == 10" in last["diff"] and not last["doubts"]


def test_cutting_cases():
    body = "import x\nwith a() as d:\n    y = 1\n    assert y == 2\n\nassert x.f() == 1\nif __name__ == '__main__':\n    g()\n    assert h() == 2\n"
    assert practice.case_at(body, 4) == (2, 4) and practice.case_at(body, 1) is None and practice.case_at(body, 9) == (9, 9)
    assert practice.without(body, [4, 6]) == "import x\n\nif __name__ == '__main__':\n    g()\n    assert h() == 2\n"
    assert practice.judged("RIGHT: A\nno wait\nRIGHT: **B**") == "B" and practice.judged(None) == "UNCLEAR"


def test_imports_are_put_right():
    slip = parse({**JOB, "files": ["shop/price.py"], "new_test": "tests/test_new.py", "check": "python3 tests/test_new.py"}, {"coder"})
    assert "from shop.price import name_of" in testing.write_prompt(slip, [])
    done = testing.finish(slip, b"from price import total\nfrom price_list import x\nassert total(1) == 1\n").decode()
    assert "from shop.price import total" in done and "from price_list import x" in done


def test_the_file_example_only_appears_for_jobs_about_files():
    slip = lambda rules: parse({**JOB, "files": ["shop/price.py"], "rules": rules}, {"coder"})
    assert "TemporaryDirectory" not in testing.write_prompt(slip("Ten items get 10% off. Change only the file shop/price.py."), [])
    p = testing.write_prompt(slip("A file that cannot be read is skipped."), [])
    assert "TemporaryDirectory" in p and "<<" not in p and ">>" not in p


def test_workers_without_tools_are_shown_the_readme(repo):  # noqa: F811
    (repo / "README.md").write_text("Prices are in cents.")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "readme"], check=True)
    r = crew(TEST)
    start(repo, r)
    assert "Prices are in cents." in next(p for who, p in r.calls if who == "coder" and "You have no tools" in p)


def test_when_two_agree_the_practice_work_is_corrected_not_the_test(repo):  # noqa: F811
    writer, practising = [], []
    co = Company({"limits": {}, "roles": {n: {"title": n, "url": "http://x", "model": n, **r} for n, r in {
        "coder": {"tools": "edit"}, "checker": {"reviews": True, "reasons": True}, "test_writer": {"writes_tests": True}}.items()}})

    def run(role, prompt, workdir, timeout):
        if role.name == "test_writer":
            writer.append(prompt)
            return Result(True, f"```python\n{TEST}```", 0.1)
        if role.name == "coder":
            practising.append(prompt)
            return Result(True, f"```python\n{GOOD if len(practising) > 1 else GOOD.replace('* 2', '+ 5')}```", 0.1)
        return Result(True, "ANSWER 1: 10\nANSWER 2: 0" if "ANSWER 1" in prompt else "Fine.\nVERDICT: PASS", 0.1)
    e = Engine(co, Store(), run)
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test" and len(writer) == 1 and len(practising) == 2
    assert "the code gives 5, the test wants 0" in practising[1] and "x + 5" in practising[1] and "double(5) == 10" not in practising[1]
    assert not e.store.events(tid)[-1]["detail"]["doubts"]


def test_an_opinion_cannot_stop_a_test_that_was_shown_to_be_right(repo):  # noqa: F811
    grumpy = crew(TEST, verdict="The two lines look alike.\nVERDICT: FAIL")

    def run(role, prompt, workdir, timeout):
        return Result(True, "ANSWER 1: 10\nANSWER 2: 0", 0.1) if role.name == "checker" and "ANSWER 1" in prompt else grumpy(role, prompt, workdir, timeout)
    e, tid, state = start(repo, run)
    assert state == "needs_test" and "look alike" in e.store.events(tid)[-1]["detail"]["objection"]


def test_a_comparison_without_assert_becomes_one(repo):  # noqa: F811
    bare = "from maths import double\ndouble(5) == 10\nif True:\n    not double(0)\nprint('ALL PASSED')\n"
    slip = parse(JOB, {"coder"})
    fixed = testing.finish(slip, bare.encode()).decode()
    assert "\nassert double(5) == 10\n" in fixed and "\n    assert not double(0)\n" in fixed
    e, tid, state = start(repo, crew(lambda n: bare))
    assert state == "needs_test" and "+assert double(5) == 10" in e.store.events(tid)[-1]["detail"]["diff"]


def test_a_test_that_checks_nothing_is_refused(repo):  # noqa: F811
    e, tid, state = start(repo, crew(lambda n: f"from maths import triple\nprint(triple({n}))\nprint('ALL PASSED')\n"))
    assert state == "needs_director" and "checks nothing" in str(e.store.events(tid)[-1]["detail"]["problems"])
    lua = parse({**JOB, "files": ["a.lua"], "new_test": "test_a.lua", "check": "lua test_a.lua"}, {"coder"})
    assert not testing.checks_something(lua, "local a = require('a')\nprint(a.x())") and testing.checks_something(lua, "assert(a.x() == 1)")


def test_functions_nobody_tests_are_named(repo):  # noqa: F811
    ws = Workspace(repo)
    try:
        slip = parse({**JOB, "rules": "double doubles, half halves"}, {"coder"})
        work = {"maths.py": b"def double(x):\n    return x * 2\ndef half(x):\n    return x / 2\ndef _own(x):\n    return 1\n"}
        assert practice.hollow(ws, slip, work, TEST.encode()) == ["half"] and ws.get("maths.py") == work["maths.py"]
    finally:
        ws.close()


def test_practice_work_that_passes_is_not_done_twice(repo):  # noqa: F811
    r = crew(TEST)
    e, tid, state = start(repo, r)
    e.store.log(tid, "you", "test_approved", {"commit": e.store.events(tid)[-1]["detail"]["commit"]})
    e.store.move(tid, "queued")
    before = [c[0] for c in r.calls].count("coder")
    assert e.run(tid) == "needs_approval" and [c[0] for c in r.calls].count("coder") == before
    assert "x * 2" in e.store.events(tid)[-1]["detail"]["diff"]


def test_a_worker_may_answer_in_one_go_and_learns_from_the_failure(repo):  # noqa: F811
    asked = []
    co = Company({"limits": {}, "roles": {n: {"title": n, "url": "http://x", "model": n, **r} for n, r in {
        "coder": {"tools": "edit", "one_answer": True}, "checker": {"reviews": True}}.items()}})

    def run(role, prompt, workdir, timeout):
        if role.name != "coder":
            return Result(True, "Fine.\nVERDICT: PASS", 0.1)
        asked.append(prompt)
        assert workdir is None
        body = GOOD if len(asked) > 1 else GOOD.replace("* 2", "* 3")
        return Result(True, f"FILE: maths.py\n```python\n{body}```\nFILE: test_maths.py\n```python\nprint(1)\n```", 0.1)
    e = Engine(co, Store(), run)
    tid = e.submit(repo, SLIP)
    assert e.run(tid) == "needs_approval" and len(asked) == 2 and "test_maths.py" not in e.store.events(tid)[-1]["detail"]["diff"]
    assert "THE TEST IT MUST PASS" in asked[0] and "x * 3" in asked[1] and "THE LAST TRY FAILED" in asked[1]


def test_one_failed_practice_is_not_held_against_the_test(repo):  # noqa: F811
    writer = []
    co = Company({"limits": {}, "roles": {n: {"title": n, "url": "http://x", "model": n, **r} for n, r in {
        "coder": {"tools": "edit"}, "checker": {"reviews": True}, "test_writer": {"writes_tests": True}}.items()}})

    def run(role, prompt, workdir, timeout):
        if role.name == "test_writer":
            writer.append(prompt)
            return Result(True, f"```python\n{TEST}```", 0.1)
        if "FILES TO WRITE" in prompt:
            return Result(True, f"```python\n{GOOD if role.name == 'checker' else GOOD.replace('return', '')}```", 0.1)
        return Result(True, "Fine.\nVERDICT: PASS", 0.1)
    e = Engine(co, Store(), run)
    tid = e.submit(repo, JOB)
    last = e.run(tid) == "needs_test" and e.store.events(tid)[-1]["detail"]
    assert last and len(writer) == 1 and last["work_by"] == "checker" and not last["doubts"]
    assert e.co.checker_for("checker") is None, "nobody may review their own work"


def practised_by_two(test, one, two):
    writer = []

    def run(role, prompt, workdir, timeout):
        if role.name == "test_writer":
            writer.append(prompt)
            return Result(True, f"```python\n{test}```", 0.1)
        if "FILES TO WRITE" in prompt:
            return Result(True, f"```python\n{one if role.name == 'coder' else two}```", 0.1)
        return Result(True, "Fine.\nVERDICT: PASS", 0.1)
    co = Company({"limits": {}, "roles": {n: {"title": n, "url": "http://x", "model": n, **r} for n, r in {
        "coder": {"tools": "edit"}, "checker": {"reviews": True}, "test_writer": {"writes_tests": True}}.items()}})
    return Engine(co, Store(), run), writer


def test_a_case_that_everyone_fails_is_cut_without_a_vote(repo):  # noqa: F811
    e, writer = practised_by_two(TEST.replace("assert double(0) == 0", "assert double(0) == 0\nassert double(1) == 7"), GOOD, GOOD.replace("x * 2", "2 * x"))
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test" and len(writer) == 2, "the writer gets one chance to put it right"
    last = e.store.events(tid)[-1]["detail"]
    assert "double(1) == 7" in writer[1] and "double(1)" not in last["diff"] and "double(5) == 10" in last["diff"] and not last["doubts"] and last["work"]


def test_a_case_that_someone_passes_is_kept(repo):  # noqa: F811
    """Each worker makes a different mistake, so nobody passes everything, yet every case was passed by someone."""
    e, writer = practised_by_two(TEST, "def double(x):\n    return x * 3\n", "def double(x):\n    return x + 5\n")
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test" and len(writer) == 1
    last = e.store.events(tid)[-1]["detail"]
    assert "double(5) == 10" in last["diff"] and "double(0) == 0" in last["diff"] and "work" not in last


def test_a_blind_answer_loses_against_test_and_practice(repo):  # noqa: F811
    e, tid, state = start(repo, second_opinion(lambda n: TEST, "ANSWER 1: 99\nANSWER 2: 0"))
    assert state == "needs_test" and not e.store.events(tid)[-1]["detail"]["doubts"]


def test_the_test_that_independent_work_agrees_with_is_picked(repo):  # noqa: F811
    drafts = [TEST.replace("== 10", "== 11"), TEST, TEST.replace("== 0", "== 4")]
    e, writer = practised_by_two(TEST, GOOD, GOOD)
    inner = e.runner
    e.runner = lambda role, *a: Result(True, f"```python\n{drafts.pop(0)}```", 0.1) if role.name == "test_writer" else inner(role, *a)
    e.co.limits["test_drafts"] = 3
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test"
    seen = e.store.events(tid)
    assert next(x["detail"] for x in seen if x["kind"] == "picked")["number"] == 2 and "== 10" in seen[-1]["detail"]["diff"]


def test_an_objection_stands_when_no_work_passes_the_whole_test(repo):  # noqa: F811
    e, writer = practised_by_two(TEST, "def double(x):\n    return x * 3\n", "def double(x):\n    return x + 5\n")
    inner = e.runner
    e.runner = lambda role, prompt, *a: Result(True, "This is wrong.\nVERDICT: FAIL", 0.1) if role.name == "checker" and "FILES TO WRITE" not in prompt else inner(role, prompt, *a)
    assert e.run(e.submit(repo, JOB)) == "needs_director"


def test_a_failure_halfway_comes_with_a_way_to_cause_one():
    slip = lambda rules: parse({**JOB, "rules": rules}, {"coder"})
    assert "last item is None" in testing.write_prompt(slip("If anything goes wrong halfway, the old records stay."), []) and "last item is None" not in testing.write_prompt(slip("Doubles."), [])


def test_broken_work_cannot_get_a_good_case_removed(repo):  # noqa: F811
    """One worker missed a rule, the other wrote something that never works. The case that shows the missed rule must stay."""
    test = TEST.replace("assert double(0) == 0", "assert double(0) == 0\nassert double(2) == 4\nassert double('a') == 'aa'")
    missed, asked = "def double(x):\n    return int(x) * 2 if str(x).isdigit() else None\n", []
    e, writer = practised_by_two(test, "def double(x):\n    raise OSError\n", missed)
    inner = e.runner

    def run(role, prompt, *a):
        if "Either of you may be wrong" in prompt and role.name == "checker" and "FILES TO WRITE" in prompt:
            asked.append(prompt)
            return Result(True, f"```python\n{GOOD}```", 0.1)
        return inner(role, prompt, *a)
    e.runner = run
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test" and len(writer) == 2 and len(asked) == 1 and "double('a')" in asked[0]
    last = e.store.events(tid)[-1]["detail"]
    assert "+assert double('a') == 'aa'" in last["diff"] and last["work_by"] == "checker" and not last["doubts"]


def test_functions_that_nothing_calls_are_called():
    slip = parse(JOB, {"coder"})
    body = b"from maths import double\ndef test_a():\n    assert double(5) == 10\ndef test_b():\n    assert double(0) == 0\ntest_a()\nprint('ALL PASSED')\n"
    out = testing.finish(slip, body).decode()
    assert out.count("test_a()") == 2 and out.count("test_b()") == 2 and out.rstrip().endswith("test_b()\n\nprint('ALL PASSED')")


def test_drafts_get_different_hints():
    slip = parse({**JOB, "rules": "Works on the list that files() returns. A file twice is one set."}, {"coder"})
    assert "TemporaryDirectory" in testing.write_prompt(slip, []) and "TemporaryDirectory" not in testing.write_prompt(slip, [], other_way=True)


def test_only_the_wrong_line_is_cut_from_a_case():
    body = "import x\nwith open('a') as f:\n    go(f)\n    assert a(1) == 2\n    assert b(1) == (\n        3)\nassert c() == 1\nwith open('b') as f:\n    assert d() == 1\n"
    cut = practice.without(body, [5])
    assert "a(1) == 2" in cut and "b(1)" not in cut and "        3)" not in cut and "go(f)" in cut
    assert "go(f)" not in practice.without(body, [3]) and "a(1)" not in practice.without(body, [3]), "a broken step takes its case along"
    assert "open('b')" not in practice.without(body, [9])
    compile(cut, "t", "exec")


def test_one_bad_line_in_a_good_test_is_cut_at_once(repo):  # noqa: F811
    good = "".join(f"assert double({n}) == {n * 2}\n" for n in range(1, 7))
    e, writer = practised_by_two(TEST.replace("assert double(0) == 0", good + "assert double(9) == 19"), GOOD, GOOD.replace("x * 2", "2 * x"))
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test" and len(writer) == 1
    diff = e.store.events(tid)[-1]["detail"]["diff"]
    assert "double(9)" not in diff and "double(6) == 12" in diff


def test_a_worse_rewrite_does_not_replace_the_last_version(repo):  # noqa: F811
    e, writer = practised_by_two(TEST, GOOD, GOOD)
    first = TEST.replace("assert double(0) == 0", "assert double(0) == 0\nassert double(3) == 6\nassert double(4) == 9")
    drafts = [first, TEST.replace("== 10", "== 1").replace("== 0", "== 5")]
    inner = e.runner
    e.runner = lambda role, *a: Result(True, f"```python\n{drafts.pop(0) if len(drafts) > 1 else drafts[0]}```", 0.1) if role.name == "test_writer" else inner(role, *a)
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test"
    diff = e.store.events(tid)[-1]["detail"]["diff"]
    assert "double(3) == 6" in diff and "double(4)" not in diff and "== 1\n" not in diff


def test_a_test_that_breaks_the_output_is_still_reported(repo):  # noqa: F811
    ws = Workspace(repo)
    try:
        slip = parse(JOB, {"coder"})
        body = b"import sys\nfrom maths import double\nsys.stdout = []\nprint(double(5))\nassert double(0) == 1\n"
        found = practice.problems(ws, slip, {"maths.py": GOOD.encode()}, body)
        assert [p["line"] for p in found] == [4, 5] and "no attribute 'write'" in found[0]["problem"]
    finally:
        ws.close()


def test_jobs_that_print_come_with_a_way_to_catch_it():
    slip = lambda rules: parse({**JOB, "rules": rules}, {"coder"})
    assert "redirect_stdout" in testing.write_prompt(slip("Prints a short message."), []) and "redirect_stdout" not in testing.write_prompt(slip("Doubles."), [])


def test_the_writer_is_told_what_exists_and_may_not_make_it_up(repo):  # noqa: F811
    ws = Workspace(repo)
    try:
        ws.put("shop/store.py", b"import sqlite3\nLIMIT = 3\nclass Box:\n    def __init__(self, path):\n        pass\n    def put(self, name, *, n=1):\n        pass\n    def _own(self):\n        pass\ndef load(path):\n    pass\n")
        ws.put("shop/__init__.py", b"")
        slip = parse({**JOB, "files": ["shop/main.py"]}, {"coder"})
        seen = practice.outline(ws, slip)
        assert "shop.store has:\nclass Box:\n    def __init__(self, path)\n    def put(self, name, *, n=1)\ndef load(path)" in seen and "_own" not in seen
        wrong = lambda text: practice.wrong_imports(ws, slip, text)
        assert "`put` from shop.store" in wrong("from shop.store import Box, put") and "`Box` from shop," in wrong("from shop import Box")
        assert not wrong("import os\nfrom shop.store import Box, load, LIMIT\nfrom shop.main import anything\nfrom shop import store, main\nfrom os import path")
    finally:
        ws.close()


def test_broken_practice_work_gets_one_repair(repo):  # noqa: F811
    e, writer = practised_by_two(TEST, "def double(x):\n    raise OSError\n", "def double(x):\n    return x.y\n")
    asked, inner = [], e.runner

    def run(role, prompt, *a):
        if "Either of you may be wrong" in prompt and "FILES TO WRITE" in prompt:
            asked.append(role.name)
            return Result(True, f"```python\n{GOOD if role.name == 'checker' else 'def double(x): return None'}\n```", 0.1)
        return inner(role, prompt, *a)
    e.runner = run
    tid = e.submit(repo, JOB)
    assert e.run(tid) == "needs_test" and sorted(asked) in (["checker"], ["checker", "coder"]) and len(writer) == 1
    assert e.store.events(tid)[-1]["detail"]["work_by"] == "checker"


def test_a_writer_sees_names_and_not_long_code():
    long = "def main(args):\n    if args:\n        return 2\n" + "    # filler\n" * 200 + "    return 0\n"
    assert practice.today("a.py", long).endswith("def main(args)") and practice.today("a.py", "x = 1\n") == "x = 1\n" and practice.today("a.lua", "-- x\n" * 300) == "-- x\n" * 300


def test_work_that_cannot_be_loaded_fails_everything():
    one = lambda text, line=3: [{"line": line, "call": "", "problem": text, "crashed": False}]
    test = "assert 1\n" * 10
    assert practice.share(one("ModuleNotFoundError: No module named 'sizes'"), test) == 1.0 and practice.share(one("it broke", 0), test) == 1.0
    assert practice.share(one("AssertionError"), test) == 0.1 and practice.share([], test) == 0


def test_a_crash_hides_the_checks_after_it():
    crash = lambda *lines: [{"line": n, "call": "", "problem": "AttributeError: no such name", "crashed": True} for n in lines]
    test = "def one():\n    g = game()\n    assert g\n    assert g.x\n\ndef two():\n    assert 1\n    assert 2\n\nwith x:\n    y = 1\n    assert y\n    assert z\n"
    assert practice.share(crash(2), test) == 2 / 6 and practice.share(crash(4), test) == 1 / 6 and practice.share(crash(11), test) == 2 / 6
    assert practice.share(crash(2, 7, 11), test) == 1.0
    assert practice.share([{**p, "crashed": False} for p in crash(3)], test) == 1 / 6


def test_a_program_that_never_starts_is_noticed(repo):  # noqa: F811
    ws = Workspace(repo)
    try:
        slip = parse({**JOB, "files": ["shop/__main__.py"]}, {"coder"})
        ws.put("shop/__main__.py", b"import sys\ndef main(args):\n    return 0\n")
        assert "never calls it" in practice.never_starts(ws, slip)
        ws.put("shop/__main__.py", b"import sys\ndef main(args):\n    return 0\nif __name__ == '__main__':\n    sys.exit(main(sys.argv[1:]))\n")
        assert practice.never_starts(ws, slip) is None
    finally:
        ws.close()
