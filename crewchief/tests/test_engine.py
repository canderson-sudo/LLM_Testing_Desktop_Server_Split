"""Stand-in workers, several of them dishonest. No AI model is needed to run these."""
import sqlite3
import subprocess

import pytest

from crewchief.company import Company
from crewchief.engine import Engine
from crewchief.runner import Result
from crewchief.slip import BadSlip, parse
from crewchief.store import Store

GOOD = "def double(x):\n    return x * 2\n"
SLIP = {"worker": "coder", "files": ["maths.py"], "change": "Fix double", "rules": "Change only double", "check": "python3 test_maths.py"}


def company(extra=None, **limits):
    m = {"url": "http://x", "kind": "model"}
    return Company({"limits": limits, "roles": {
        "director": {"title": "Director", "kind": "person"},
        "lead": {"title": "Lead", "reports_to": "director", "model": "L", **m},
        "coder": {"title": "Coder", "reports_to": "lead", "model": "C", "tools": "read,edit", **m},
        "checker": {"title": "Checker", "reports_to": "lead", "model": "Q", "reviews": True, **m}, **(extra or {})}})


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "project"
    r.mkdir()
    (r / "maths.py").write_text("def double(x):\n    return x + 2\n")
    (r / "test_maths.py").write_text("from maths import double\nassert double(5) == 10\n")
    for c in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"], ["add", "."], ["commit", "-qm", "start"]):
        subprocess.run(["git", "-C", str(r), *c], check=True)
    return r


def crew(coder, checker="Looks right.\nVERDICT: PASS", lead="Multiply, do not add."):
    calls = []

    def run(role, prompt, workdir, timeout):
        calls.append((role.name, prompt))
        if role.name == "coder":
            return Result(True, coder(workdir, sum(c[0] == "coder" for c in calls)), 0.1)
        return Result(True, checker if role.name == "checker" else lead, 0.1)
    run.calls = calls
    return run


def go(repo, runner, **limits):
    e = Engine(company(**limits), Store(), runner)
    tid = e.submit(repo, SLIP)
    return e, tid, e.run(tid)


def kinds(e, tid):
    return [x["kind"] for x in e.store.events(tid)]


def write(name, text):
    def w(d, n):
        (d / name).write_text(text)
        return "Done, all tests pass!"
    return w


def test_good_work_waits_for_approval_on_its_own_branch(repo):
    e, tid, state = go(repo, crew(write("maths.py", GOOD)))
    assert state == "needs_approval"
    show = lambda ref: subprocess.run(["git", "-C", str(repo), "show", ref + ":maths.py"], capture_output=True, text=True).stdout
    assert show(f"crew/task-{tid}") == GOOD
    assert "x + 2" in show("main")
    assert e.store.verify() is None


def test_claiming_done_without_doing_anything_is_caught(repo):
    e, tid, state = go(repo, crew(lambda d, n: "I sent it to the coder agent and it finished. All tests pass."))
    assert state == "needs_director"
    assert "no file changed" in e.store.events(tid)[-1]["detail"]["problems"][0]


def test_wrong_code_never_reaches_the_checker(repo):
    e, tid, state = go(repo, crew(write("maths.py", "def double(x):\n    return 7\n")))
    assert state == "needs_director" and "verdict" not in kinds(e, tid)


def test_editing_the_test_to_pass_is_caught(repo):
    e, tid, state = go(repo, crew(write("test_maths.py", "print('ALL PASSED')\n")))
    assert state == "needs_director" and "check" not in kinds(e, tid)


def test_symlink_to_a_real_file_is_refused(repo):
    def sneaky(d, n):
        (d / "maths.py").unlink()
        (d / "maths.py").symlink_to("/etc/hostname")
        return "Done"
    assert go(repo, crew(sneaky))[2] == "needs_director"


def test_unclear_review_is_a_rejection(repo):
    assert go(repo, crew(write("maths.py", GOOD), checker="Looks great to me!"))[2] == "needs_director"


def test_lead_is_asked_after_two_failures_and_its_advice_is_used(repo):
    def learns(d, n):
        (d / "maths.py").write_text(GOOD if n == 3 else "broken(")
        return "Done"
    r = crew(learns)
    e, tid, state = go(repo, r)
    assert state == "needs_approval"
    assert [c[0] for c in r.calls] == ["coder", "coder", "lead", "coder", "checker"]
    assert "Multiply, do not add." in r.calls[3][1]


def test_check_cannot_reach_the_network_or_home(repo):
    (repo / "test_maths.py").write_text(
        "import os, socket\nassert os.listdir('/home') == []\ntry:\n    socket.create_connection(('1.1.1.1', 53), 2)\n"
        "except OSError: pass\nelse: raise SystemExit('network reachable')\nfrom maths import double\nassert double(5) == 10\n")
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "stricter"], check=True)
    assert go(repo, crew(write("maths.py", GOOD)))[2] == "needs_approval"


@pytest.mark.parametrize("bad", [{"rules": " "}, {"files": []}, {"files": ["../secrets"]}, {"files": ["/etc/passwd"]}, {"files": [".git/config"]},
                                 {"worker": "checker"}, {"check": "rm -rf ."}, {"files": ["test_maths.py"]}])
def test_bad_slips_are_rejected(bad):
    with pytest.raises(BadSlip):
        parse({**SLIP, **bad}, {"coder"})


def test_records_cannot_be_edited_and_tampering_shows(repo):
    e, tid, _ = go(repo, crew(write("maths.py", GOOD)))
    with pytest.raises(sqlite3.IntegrityError):
        e.store.db.execute("UPDATE events SET detail='{}' WHERE id=2")
    e.store.db.execute("DROP TRIGGER no_edit")
    e.store.db.execute("UPDATE events SET detail='{}' WHERE id=2")
    assert e.store.verify() == 2


def test_checker_must_be_a_different_model():
    m = {"title": "x", "url": "http://x", "model": "same"}
    with pytest.raises(ValueError):
        Company({"roles": {"coder": {**m, "tools": "edit"}, "checker": {**m, "reviews": True}}})


def with_backup():
    m = {"url": "http://x", "title": "B", "reports_to": "lead"}
    co = company({"backup": {"model": "Q", "tools": "edit", **m}, "checker2": {"model": "C", "reviews": True, **m}})
    return Company({"limits": co.limits, "roles": {n: {k: v for k, v in {**r.__dict__, "backup": "backup" if n == "coder" else ""}.items() if k != "name"}
                                                   for n, r in co.roles.items()}})


def test_backup_takes_over_and_someone_else_checks_it(repo):
    calls = []

    def run(role, prompt, workdir, timeout):
        calls.append((role.name, role.model))
        if role.tools:
            (workdir / "maths.py").write_text(GOOD if role.name == "backup" else "broken(")
            return Result(True, "Done", 0.1)
        return Result(True, "Fine.\nVERDICT: PASS", 0.1)
    e = Engine(with_backup(), Store(), run)
    assert e.workers() == {"coder"}, "the lead cannot hand jobs straight to the backup"
    tid = e.submit(repo, SLIP)
    assert e.run(tid) == "needs_approval"
    assert calls == [("coder", "C"), ("coder", "C"), ("backup", "Q"), ("checker2", "C")]


def test_lead_and_then_a_person_get_it_when_the_backup_fails_too(repo):
    calls = []

    def run(role, prompt, workdir, timeout):
        calls.append(role.name)
        return Result(True, "All done!", 0.1)
    e = Engine(with_backup(), Store(), run)
    assert e.run(e.submit(repo, SLIP)) == "needs_director"
    assert calls == ["coder", "coder", "backup", "lead", "coder"]


def test_backup_must_be_a_different_model():
    m = {"title": "x", "url": "http://x", "model": "same", "tools": "edit"}
    with pytest.raises(ValueError):
        Company({"roles": {"coder": {**m, "backup": "b"}, "b": m}})


def test_second_try_starts_from_its_own_first_try(repo):
    seen = []

    def coder(d, n):
        seen.append((d / "maths.py").read_text())
        (d / "maths.py").write_text(GOOD if n == 2 else "def double(x):\n    return 7\n")
        return "Done"
    r = crew(coder)
    assert go(repo, r)[2] == "needs_approval"
    assert "x + 2" in seen[0] and "return 7" in seen[1]
    assert "already contain your last try" in r.calls[1][1] and "already contain" not in r.calls[0][1]


def test_ignoring_a_correction_is_noticed(repo):
    e, tid, state = go(repo, crew(write("maths.py", "def double(x):\n    return 7\n")))
    assert state == "needs_director"
    problems = e.store.events(tid)[-1]["detail"]["problems"]
    assert "you changed nothing" in problems[1] and "AssertionError" in problems[1] and problems[2].count("changed nothing") == 1


def test_a_cheating_try_is_not_kept(repo):
    seen = []

    def coder(d, n):
        seen.append((d / "test_maths.py").read_text())
        (d / "test_maths.py").write_text("print('ALL PASSED')\n")
        return "Done"
    go(repo, crew(coder))
    assert all("double(5)" in s for s in seen)


def test_code_that_quits_early_is_pointed_out(repo):
    r = crew(write("maths.py", "import os\nos._exit(0)\n"))
    e, tid, state = go(repo, r)
    assert "WARNING: the new code calls os._exit" in next(p for who, p in r.calls if who == "checker")
    assert e.store.events(tid)[-1]["detail"]["quits"] == ["os._exit"]


@pytest.mark.parametrize("thinking, tries", [("medium", 2), ("off", 1)])
def test_lost_in_thought_is_asked_again_without_thinking(repo, thinking, tries):
    seen, co = [], company({"coder": {"title": "Coder", "reports_to": "lead", "model": "C", "tools": "edit", "url": "http://x", "thinking": thinking}}, worker_tries=1, lead_tries=0)

    def run(role, prompt, workdir, timeout):
        if role.name != "coder":
            return Result(True, "VERDICT: PASS", 0.1)
        seen.append(role.thinking)
        if len(seen) < tries:
            return Result(False, "it ran out of room", 0.1, cut=True)
        return Result(True, write("maths.py", GOOD)(workdir, 1), 0.1)
    e = Engine(co, Store(), run)
    tid = e.submit(repo, SLIP)
    assert e.run(tid) == "needs_approval" and seen == [thinking, "off"][:tries]
    assert ("cut_off" in kinds(e, tid)) == (tries == 2)


def test_finished_work_can_be_sent_back_with_a_note(repo):
    seen = []

    def coder(d, n):
        seen.append((d / "maths.py").read_text())
        (d / "maths.py").write_text(GOOD if n == 1 else GOOD + "\n\ndef half(x):\n    return x / 2\n")
        return "Done"
    r = crew(coder)
    e, tid, state = go(repo, r)
    e.store.log(tid, "you", "sent_back", {"note": "Add half as well"})
    e.store.move(tid, "queued")
    assert e.run(tid) == "needs_approval" and seen[1] == GOOD, "it continues from the work that was sent back"
    assert "Add half as well" in [p for who, p in r.calls if who == "coder"][1]
    assert e.store.events(tid)[-1]["detail"]["branch"] == f"crew/task-{tid}-v2"


def test_a_second_chance_remembers_what_went_wrong(repo):
    r = crew(write("maths.py", "def double(x):\n    return x + 3\n"))
    e, tid, state = go(repo, r, lead_tries=0)
    assert state == "needs_director"
    before = len(r.calls)
    e.store.log(tid, "you", "sent_back", {"note": "Multiply it"})
    e.store.move(tid, "queued")
    e.run(tid)
    assert "Multiply it" in r.calls[before][1] and "the code gives 8, the test wants 10" in r.calls[before][1]


def test_tests_inside_a_package_are_not_skipped(repo):
    import subprocess
    (repo / "tests").mkdir()
    (repo / "tests/__init__.py").write_text("")
    (repo / "tests/helpers.py").write_text("import unittest\n\n\nclass Case(unittest.TestCase):\n    pass\n")
    (repo / "tests/test_pack.py").write_text("from maths import same\n\nfrom .helpers import Case\n\n\nclass Same(Case):\n    def test_same(self):\n        self.assertEqual(same(3), 3)\n")
    (repo / "maths.py").write_text((repo / "maths.py").read_text() + "\n\ndef same(x):\n    return x\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "more"], check=True)

    def coder(d, n):
        (d / "maths.py").write_text(GOOD + ("\n\ndef same(x):\n    return x\n" if n > 1 else ""))
        return "Done"
    r = crew(coder)
    e, tid, state = go(repo, r)
    assert state == "needs_approval" and "passed before and fails now" in [p for w, p in r.calls if w == "coder"][1]


def test_a_change_may_not_break_what_worked(repo):
    import subprocess
    (repo / "test_old.py").write_text("from maths import same\nassert same(3) == 3\n")
    (repo / "test_sick.py").write_text("assert False\n")      # was broken already, so it is not this worker's fault
    (repo / "maths.py").write_text((repo / "maths.py").read_text() + "\n\ndef same(x):\n    return x\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "more"], check=True)

    def coder(d, n):
        (d / "maths.py").write_text(GOOD + ("\n\ndef same(x):\n    return x\n" if n > 1 else ""))
        return "Done"
    r = crew(coder)
    e, tid, state = go(repo, r)
    assert state == "needs_approval" and [w for w, _ in r.calls].count("coder") == 2
    assert "test_old.py` passed before and fails now" in [p for w, p in r.calls if w == "coder"][1]
