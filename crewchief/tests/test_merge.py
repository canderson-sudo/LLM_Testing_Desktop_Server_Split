import subprocess

import pytest

from crewchief.workspace import MergeRefused, Workspace, merge_checked, signed, undo_merge
from tests.test_server import finish, job, web  # noqa: F401  (fixture)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "p"
    r.mkdir()
    g(r, "init", "-q", "-b", "main")
    g(r, "config", "user.name", "t")
    g(r, "config", "user.email", "t@example.com")
    save(r, "start", a="A = 1\n", b="B = 1\n", check="from a import A\nfrom b import B\nassert A + B <= 3\n")
    return r


def g(r, *a):
    return subprocess.run(["git", "-C", str(r), *a], check=True, capture_output=True, text=True).stdout.strip()


def save(r, msg, **files):
    for n, text in files.items():
        (r / f"{n}.py").write_text(text)
    g(r, "add", ".")
    g(r, "commit", "-qm", msg)


def branch(r, name, **files):
    g(r, "checkout", "-qb", name, "main")
    save(r, name, **files)
    g(r, "checkout", "-q", "main")


def refused(r, name):
    before = g(r, "rev-parse", "HEAD")
    with pytest.raises(MergeRefused):
        merge_checked(r, name, "python3 check.py", "m")
    assert g(r, "rev-parse", "HEAD") == before and g(r, "status", "--porcelain") == ""
    assert len(g(r, "worktree", "list").splitlines()) == 1


def test_clashing_work_leaves_the_project_untouched(repo):
    branch(repo, "one", a="A = 2\n")
    save(repo, "other", a="A = 0\n")
    refused(repo, "one")


def test_two_good_jobs_that_break_together_are_caught(repo):
    branch(repo, "one", a="A = 2\n")
    branch(repo, "two", b="B = 2\n")
    merge_checked(repo, "one", "python3 check.py", "m")
    assert (repo / "a.py").read_text() == "A = 2\n"
    refused(repo, "two")


def test_the_same_job_cannot_be_queued_twice(web):  # noqa: F811
    tid = web("/api/tasks", job("pages.py", "test_pages.py"))[1]["id"]
    status, out = web("/api/tasks", job("pages.py", "test_pages.py"))
    assert status == 400 and f"Job #{tid} is already" in out["error"]
    finish(web, tid)
    web(f"/api/tasks/{tid}/reject", {})
    assert web("/api/tasks", job("pages.py", "test_pages.py"))[0] == 201


def test_work_is_saved_in_a_project_without_a_name_and_address(repo, monkeypatch):
    """It happened after 50 minutes of work: git refused to save, and all of it was lost."""
    branch(repo, "crew/x", b="B = 2\n")
    for c in ("user.name", "user.email"):
        g(repo, "config", "--unset", c)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    g(repo, "config", "user.useConfigOnly", "true")      # never make one up from the computer's name
    ws = Workspace(repo)
    try:
        ws.put("a.py", b"A = 0\n")
        saved = ws.save_branch("crew/y", ["a.py"], "Smaller A")
    finally:
        ws.close()
    assert g(repo, "log", "-1", "--format=%an", saved) == "Crewchief"
    merged = merge_checked(repo, "crew/x", "python3 check.py", "m")
    assert undo_merge(repo, merged, "back") and (repo / "b.py").read_text() == "B = 1\n"
    g(repo, "config", "user.name", "Ann")
    g(repo, "config", "user.email", "ann@example.com")
    assert signed(repo) == [], "a name the person did set is kept"
