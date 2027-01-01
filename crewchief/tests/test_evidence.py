"""A rejection has to be shown, not just said."""
import pytest

from crewchief import evidence
from crewchief.engine import read_verdict
from crewchief.workspace import Workspace
from tests.test_engine import GOOD, crew, go, repo, write  # noqa: F401  (fixture)

FAIL = "It is wrong.\n{}\nVERDICT: FAIL"


T = "TRY: {}\nCORRECT: {}".format


@pytest.mark.parametrize("line,answer,want", [
    ("double(5)", "11", "broken"), ("double(5)", "10", "fine"), ("maths.double(2)", "4", "fine"), ("double(None)", "0", "broken"), ("dubble(1)", "2", "unusable"),
    ("double(5", "10", "unusable"), ("double(None)", "TypeError", "fine"), ("double(None)", "TypeError('x')", "fine"), ("double(1)", "ValueError", "broken"), ("double(1); import os", "2", "unusable"),
    ("x = 4; double(x)", "8", "fine"), ("x = [1]; double(x); x", "[2]", "broken"), ("double('ab')", "abab", "fine"), ("double(5)", "a number", "unusable"), ("double(5)", "", "unusable"),
    ("double(0.1) + 0.1", "0.3", "fine"), ("double(1) == 2", "True", "fine"), ("double(0.5)", "True", "broken")])
def test_each_example_is_really_run(repo, line, answer, want):  # noqa: F811
    ws = Workspace(repo)
    try:
        ws.put("maths.py", GOOD.encode())
        assert evidence.try_proof(ws, ["maths.py"], line, answer)[0] == want
        assert ws.changes() == ["maths.py"]
    finally:
        ws.close()


def reviewed(repo, *answers):  # noqa: F811
    asked, ws = [], Workspace(repo)
    ws.put("maths.py", GOOD.encode())

    def ask(prompt):
        asked.append(prompt)
        return answers[min(len(asked), len(answers)) - 1]
    try:
        return (*evidence.review(ask, "Review", read_verdict, ws, ["maths.py"]), asked)
    finally:
        ws.close()


def test_shown_problems_reject_and_unshown_ones_only_warn(repo):  # noqa: F811
    ok, why, doubt, asked = reviewed(repo, FAIL.format(T("double(5)", 11)))
    assert not ok and "It must give 11, but it gives 10" in why and len(asked) == 1
    ok, why, doubt, asked = reviewed(repo, FAIL.format(T("double(5)", 10)))
    assert ok and "It is wrong" in doubt and len(asked) == 2 and "It gives 10, the same as your CORRECT line" in asked[1]
    ok, why, doubt, asked = reviewed(repo, FAIL.format(T("double(5)", 10)), "I was mistaken.\nVERDICT: PASS")
    assert ok and not doubt
    assert reviewed(repo, FAIL.format(T("**`double(5)`**", "`11`")))[0] is False
    assert reviewed(repo, "It is wrong.\nVERDICT: FAIL")[0] is False, "an example that cannot be run cancels nothing"


def test_broken_rules_and_silence_still_reject(repo):  # noqa: F811
    assert reviewed(repo, FAIL.format("TRY: ** none (the list is changed)"))[0] is False
    assert reviewed(repo, FAIL.format("TRY: none"))[0] is False
    assert reviewed(repo, None)[0] is False
    assert reviewed(repo, "Looks good to me!")[0] is False
    assert reviewed(repo, None, "Fine\nVERDICT: PASS")[0] is True


def test_a_doubt_reaches_the_person_but_not_the_worker(repo):  # noqa: F811
    e, tid, state = go(repo, crew(write("maths.py", GOOD), checker=FAIL.format(T("double(5)", 10))))
    assert state == "needs_approval" and "It is wrong" in e.store.events(tid)[-1]["detail"]["doubt"]


def test_an_example_may_use_a_scratch_folder(repo):  # noqa: F811
    ws = Workspace(repo)
    try:
        ws.put("maths.py", b"import os\ndef count(d):\n    return len(os.listdir(d))\n")
        assert evidence.try_proof(ws, ["maths.py"], "(pathlib.Path(d) / 'a').write_text('x'); count(d)", "2") == ("broken", "1")
    finally:
        ws.close()


def test_unproven_objections_end_with_a_person_who_sees_the_work(repo):  # noqa: F811
    e, tid, state = go(repo, crew(write("maths.py", GOOD), checker="I just do not like it.\n**FAIL**"))
    last = e.store.events(tid)[-1]["detail"]
    assert state == "needs_approval" and last["unproven"] and "do not like it" in last["doubt"] and "x * 2" in last["diff"]
    e, tid, state = go(repo, crew(write("maths.py", GOOD), checker=FAIL.format(T("double(5)", 11))))
    assert state == "needs_director", "a shown fault is never handed over as finished work"


def test_new_files_are_shown_without_diff_marks():
    from crewchief.workspace import readable
    new = "--- before/a.html\n+++ after/a.html\n@@ -0,0 +1,2 @@\n+<p>\n++1\n"
    old = "--- before/b.py\n+++ after/b.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
    assert readable(new + old) == "NEW FILE a.html:\n<<<\n<p>\n+1\n>>>\n" + old


def test_another_reviewer_settles_an_objection_without_proof(repo):  # noqa: F811
    base = crew(write("maths.py", GOOD), checker="The tag looks odd.\nVERDICT: FAIL")
    e, tid, state = go(repo, base)
    assert state == "needs_approval" and e.store.events(tid)[-1]["detail"].get("unproven")

    from crewchief.company import Company
    from crewchief.engine import Engine
    from crewchief.runner import Result
    from crewchief.store import Store
    from tests.test_engine import SLIP
    seen = []

    def run(role, prompt, workdir, timeout):
        seen.append((role.name, prompt))
        if role.name == "coder":
            (workdir / "maths.py").write_text(GOOD)
            return Result(True, "Done", 0.1)
        return Result(True, "The tag looks odd.\nVERDICT: FAIL" if role.name == "checker" else "It is fine.\nVERDICT: PASS", 0.1)
    co = Company({"limits": {}, "roles": {n: {"title": n, "url": "http://x", "model": n, **r} for n, r in {
        "coder": {"tools": "edit"}, "checker": {"reviews": True}, "relief": {"reviews": True}}.items()}})
    e = Engine(co, Store(), run)
    tid = e.submit(repo, SLIP)
    assert e.run(tid) == "needs_approval" and [w for w, _ in seen].count("coder") == 1
    assert "tag looks odd" in seen[-1][1] and "tag looks odd" in e.store.events(tid)[-1]["detail"]["doubt"]
