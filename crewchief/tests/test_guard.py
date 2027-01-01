import subprocess

from crewchief import guard
from crewchief.runner import Result
from crewchief.store import Store
from crewchief.engine import Engine
from tests.test_engine import GOOD, SLIP, company, crew, repo, write  # noqa: F401  (fixture)

GUARD = {"guard": {"title": "Security", "url": "http://x", "model": "S", "guards": True}}


def test_reading_findings():
    assert guard.holes("Hmm.\nHOLE: none") == [] and guard.holes("**HOLE:** none.") == []
    assert guard.holes("Looks safe") is None and guard.holes(None) is None
    assert guard.holes("HOLE: SQL injection on line 2\nHOLE: SQL injection on line 2\nHOLE: debug mode") == ["SQL injection on line 2", "debug mode"]


def job(repo, found, verdict):  # noqa: F811
    base = crew(write("maths.py", GOOD))

    def run(role, prompt, workdir, timeout):
        if role.name == "guard":
            return Result(True, found, 0.1)
        if "CLAIM:" in prompt:
            return Result(True, verdict, 0.1)
        return base(role, prompt, workdir, timeout)
    e = Engine(company(GUARD), Store(), run)
    tid = e.submit(repo, SLIP)
    assert e.run(tid) == "needs_approval", "findings inform the person, they do not block"
    subprocess.run(["git", "-C", str(repo), "branch", "-D", f"crew/task-{tid}"], check=True, capture_output=True)
    return e.store.events(tid)[-1]["detail"]["holes"]


def test_only_findings_a_second_model_backs_reach_the_person(repo):  # noqa: F811
    assert job(repo, "HOLE: anyone can log in", "True.\nVERDICT: FAIL") == ["anyone can log in"]
    assert job(repo, "HOLE: anyone can log in", "Nonsense.\nVERDICT: PASS") == []
    assert job(repo, "HOLE: anyone can log in", "Not sure") == ["anyone can log in"]
    assert "no usable answer" in job(repo, "Everything looks great!", "")[0]
